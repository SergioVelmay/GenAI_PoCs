# Fase 3 · Comparativa de los tres carriles de ingesta

**Objetivo:** indexar el mismo corpus de conocimiento de Genaipocs (políticas, FAQs, guías de
recintos, fichas de eventos y guía del centro de ayuda) en tres carriles (gestionado, SDK nativo y
framework) y tres nubes (GCP desde la [pasada 3.G](#7-gcp-pasada-3g)), con la misma cola de eventos
delante, para decidir con datos qué carril usar en cada caso.

Commits: `d6bf978` (3.1, indexación event-driven con RabbitMQ y pgvector), `1169d4a` (3.2, carril
C con LlamaIndex), `1325956` (3.3, SQS y Service Bus con test de contrato común), `f15489f` (3.4,
carril B en la nube y Terraform base) y `d222d22` (3.5, carril A gestionado, comparativa y cierre).
Pasada GCP: [sección 7](#7-gcp-pasada-3g). Pasada de paridad (parsing gestionado, eventos
"documento publicado" y log tipo Kafka en las tres nubes): [sección 8](#8-paridad-pasada-3p).

> Estado: implementación, IaC y tests completos y verificados en local (sin coste). **Azure
> validado en la nube** (18-10-2026, [sección 6](#6-resultados-en-azure-18-10-2026)); las cifras
> reales de AWS y GCP están **pendientes de validación**
> ([pendientes-cloud.md](pendientes-cloud.md)).

## 1. Qué se compara

| | Carril A · Gestionado | Carril B · SDK nativo | Carril C · Framework |
|---|---|---|---|
| **Quién trocea y embebe** | El servicio | Nuestro código (`DocumentIndexer`) | LlamaIndex (`IngestionPipeline`) |
| **Azure** | Indexer + skillset de AI Search (vectorización integrada) | `azure-search-documents` + Azure OpenAI | LlamaIndex + `PGVectorStore` (*) |
| **AWS** | Bedrock Knowledge Base (S3 → S3 Vectors) | `boto3` S3 Vectors + Titan v2 | LlamaIndex + `PGVectorStore` (*) |
| **GCP** | RAG Engine (Cloud Storage → `RagManagedDb`), un corpus por ACL | Agent Retrieval (antes Vector Search 2.0) + `gemini-embedding-001` | LlamaIndex + `PGVectorStore` (*) con `GeminiEmbedding` |
| **Local (sin coste)** | El servicio gestionado no se emula; la subida incremental del corpus sí se prueba con Azurite y el S3 del AWS Emulator (checkpoint G→13) | pgvector + embeddings deterministas | pgvector + embeddings deterministas |
| **Código** | [azure_search_managed.py](../packages/genaipocs_core/src/genaipocs_core/adapters/azure_search_managed.py), [bedrock_kb.py](../packages/genaipocs_core/src/genaipocs_core/adapters/bedrock_kb.py), [gcp_rag_engine.py](../packages/genaipocs_core/src/genaipocs_core/adapters/gcp_rag_engine.py) | [indexer.py](../packages/genaipocs_core/src/genaipocs_core/application/ingestion/indexer.py), [azure_search.py](../packages/genaipocs_core/src/genaipocs_core/adapters/azure_search.py), [s3_vectors.py](../packages/genaipocs_core/src/genaipocs_core/adapters/s3_vectors.py), [gcp_vector_search.py](../packages/genaipocs_core/src/genaipocs_core/adapters/gcp_vector_search.py) | [llamaindex.py](../packages/genaipocs_core/src/genaipocs_core/adapters/llamaindex.py) |
| **IaC** | [aws/lane_a.tf](../infra/terraform/aws/lane_a.tf), [azure/lane_a.tf](../infra/terraform/azure/lane_a.tf), [gcp/lane_a.tf](../infra/terraform/gcp/lane_a.tf) | [aws/main.tf](../infra/terraform/aws/main.tf), [azure/main.tf](../infra/terraform/azure/main.tf), [gcp/vector_search.tf](../infra/terraform/gcp/vector_search.tf) | Esquema `llamaindex` en PostgreSQL |

(*) En la nube, el carril C usaría Aurora PostgreSQL / Azure Database for PostgreSQL / Cloud SQL o
AlloyDB (fases 13-15).
LlamaIndex también tiene integraciones con AI Search y OpenSearch; se eligió pgvector para comparar
el framework, no el almacén.

Delante de los carriles B y C hay la **misma cola** con cuatro brokers intercambiables (RabbitMQ,
SQS, Service Bus y Pub/Sub desde la [3.G1](#71-pubsub-en-el-contrato-de-brokers-3g1)) y un test de
contrato común. El carril A no la necesita: el servicio sondea el origen
(indexer programado) o se sincroniza bajo demanda (ingestion job).

```mermaid
flowchart LR
  P["Productor"] -->|"un evento por documento"| Q["Cola (4 brokers)"]
  Q --> W["Worker"]
  W -->|"carril B"| B["DocumentIndexer + ledger"]
  W -->|"carril C"| C["Pipeline de LlamaIndex"]
  B --> VS[("Almacén vectorial")]
  C --> PG[("pgvector")]
  M["managed_ingestion.py"] -->|"carril A: solo lo que cambia"| BK[("Bucket de la nube")]
  BK --> S["Servicio gestionado"]
```

El detalle de qué servicio hace cada papel en cada nube está en la tabla de arriba.

## 2. Resumen

| Dimensión | A · Gestionado | B · SDK nativo | C · Framework |
|---|---|---|---|
| **Coste fijo** | Azure: AI Search **Basic** si se quiere identidad gestionada (~70 €/mes); Free solo con claves. AWS: ~0. GCP: RAG Engine Basic = Spanner de 100 PU **por horas** (efímero) | ~0 en las tres (AI Search Free, S3 Vectors y Agent Retrieval por uso; coste real de este último pendiente) | El de PostgreSQL (ya existente para el negocio) |
| **Coste variable** | Embeddings + operaciones; en Free, 20 documentos enriquecidos/día por indexer | Embeddings + escrituras | Embeddings + escrituras |
| **Control** | Bajo: troceo por caracteres o tokens configurables, sin código propio en la cadena | Total: chunking, metadatos, idempotencia, orden de escritura | Alto, dentro de lo que exponen los componentes |
| **Tiempo de implantación** | Horas: IaC + subir documentos | Días: cola, worker, ledger, adaptadores, tests | Horas-días: pipeline + stores; el tiempo se va en los bordes |
| **Lock-in** | Alto: definición y semántica propias de cada nube | Bajo: puertos propios, adaptadores pequeños | Medio: lock-in al framework y a su esquema |
| **Incremental y borrados** | Nativo (marca de agua y soft delete / sincronización con `DELETE`). GCP: importa lo nuevo, pero los borrados son **nuestros** (`prune`) | Propio: hash de contenido + ledger + borrado de chunks obsoletos | `DocstoreStrategy.UPSERTS` (hash del documento) |
| **Huecos durante un cambio** | Gestionado por el servicio | Ninguno: primero upsert y después borrado de lo obsoleto | Sí: borra los nodos antiguos antes de insertar los nuevos |
| **Estrategias de troceo** | Páginas/tokens fijos (+ semántico/jerárquico en Bedrock) | Fijo y por frases (propios) | Fijo, frases, semántico, jerárquico |
| **Observabilidad** | Estado del indexer / ingestion job | Logs propios, DLQ, métricas a medida | Igual que B + callbacks del framework |

## 3. Detalle por dimensión

### Coste

- Los **embeddings no son el problema** en este corpus: `text-embedding-3-small` y Titan v2 rondan
  0,02 $ por millón de tokens, y el corpus completo son del orden de 10⁵ tokens (céntimos).
  Lo que pesa es la **capacidad fija** y las **reindexaciones completas** (cambiar de chunker o de
  modelo obliga a reembeber todo; por eso `pipeline_version` vive en el ledger).
- **Deduplicación = ahorro**: los carriles B y C no vuelven a embeber un documento sin cambios
  (comprobado: republicar el corpus produce `unchanged` sin llamadas al modelo).
- **AI Search Free no admite identidad gestionada**: el carril A en Azure obliga a elegir entre
  ~0 € con claves (cuenta de Storage con claves habilitadas y API key de Azure OpenAI en el skillset)
  o Basic (~70 €/mes) sin secretos. La variable `search_sku` de Terraform activa uno u otro modo.
- **S3 Vectors frente a OpenSearch Serverless**: sin capacidad mínima reservada; se paga
  almacenamiento y consultas. A cambio no hay BM25 nativo (la búsqueda híbrida en AWS exigirá
  OpenSearch o un BM25 aparte en la fase 4). **Resuelto en la fase 4:** en AWS el carril B se
  queda en búsqueda semántica (no se inventa BM25 sobre S3 Vectors y la KB rechaza `HYBRID`); en
  GCP, Agent Retrieval sí trae híbrida en el servidor con RRF
  ([fase 4](fase-4-retrieval.md#gcp-pasada-4g)).

### Control

- El carril B decide **cada detalle**: chunking por frases sin cortar títulos, cabecera contextual con
  el título, metadatos filtrables, ids deterministas, orden de escritura seguro ante fallos.
- El carril A trocea por **caracteres o tokens** con solape. Bedrock admite troceo semántico y
  jerárquico; AI Search necesita una custom skill (una Azure Function) para cualquier lógica propia.
- El carril C da muchas estrategias por configuración, pero sus decisiones por defecto hay que
  revisarlas. Ejemplo: por defecto **embebe todos los metadatos** (ids y hashes incluidos), lo que
  ensucia los embeddings. Aquí se excluyen explícitamente.

### Tiempo de implantación

- **A**: la vía más rápida a un RAG funcional; la IaC de este repo (KB + data source + rol) son
  ~150 líneas de Terraform. Las sorpresas están en los límites del tier y en los permisos.
- **B**: lo más lento de construir (cola, worker, ledger, cuatro brokers: RabbitMQ, SQS, Service
  Bus y Pub/Sub; cuatro almacenes: pgvector, AI Search, S3 Vectors y Agent Retrieval), pero cada pieza
  es pequeña, testeable con adaptadores en memoria y verificada con tests de contrato.
- **C**: arranque rápido; el tiempo se va en los bordes del framework (ver hallazgos).

### Lock-in

- **A**: la definición (skillset, index projections, ingestion job) no se puede llevar de una nube a otra.
  Migrar significa rehacer la ingesta.
- **B**: el caso de uso no conoce ninguna nube. Cambiar de AI Search a S3 Vectors o a Agent
  Retrieval (`gcp_vector_search`) es cambiar `INDEXER__VECTOR_STORE`; cambiar de RabbitMQ a SQS o a
  Pub/Sub, `INDEXER__BROKER`.
- **C**: portable entre nubes, pero atado al framework: su esquema de tablas (esquema `llamaindex`,
  fuera de Alembic) y sus dependencias (obligó a bajar SQLAlchemy de 2.1 a 2.0).

## 4. Hallazgos durante la implementación (verificados)

| Hallazgo | Carril | Cómo se detectó | Resolución |
|---|---|---|---|
| RabbitMQ 4.3: `nack(requeue)` ya no cuenta para `x-delivery-limit` (bucle infinito) | B/C (cola) | Test de integración colgado | `reject(requeue=True)` + *delayed retry* del broker |
| Service Bus: `delivery_count` vale 0 en la primera entrega | B/C (cola) | Test de contrato | Entrega = `delivery_count + 1` |
| LlamaIndex 0.14: `HierarchicalNodeParser` no trocea por la ruta asíncrona | C | Test unitario (1 nodo en vez de 37) | Componente propio que usa la ruta síncrona |
| `PostgresDocumentStore.from_params` roto en la combinación de versiones | C | Lectura del código fuente | Construcción explícita con `PostgresKVStore` |
| Chunker nativo dejaba títulos huérfanos (29 % de cortes en guías largas) | B | `chunking_report.py` | Los títulos viajan con la frase siguiente (0 %) |
| Troceo semántico sin tope de tamaño (chunk de 562 tokens) | C | `chunking_report.py` | `SentenceSplitter` encadenado como tope |
| AI Search Free no admite identidad gestionada | A | Documentación oficial | Modo dual (claves en Free, MI en Basic) |
| El emulador de AWS de la comunidad que se valoró exige cuenta desde marzo de 2026 | Local | Documentación oficial | ElasticMQ (Apache-2.0) para SQS; desde el checkpoint G→13, además, el AWS Emulator oficial para fidelidad e IaC (ElasticMQ se mantiene para ejecutar el sistema en local) |

Calidad del troceo (guías largas, sin coste; `scripts/chunking_report.py --doc-type handbook`):

| Estrategia | Chunks | Tokens (mediana) | Máx. | Cortan frases |
|---|---|---|---|---|
| B nativo · fijo (80 palabras) | 16 | 109 | 143 | 75 % |
| B nativo · frases (80 palabras) | 17 | 98 | 133 | 0 % |
| C LlamaIndex · fijo (128 tokens) | 16 | 115 | 120 | 81 % |
| C LlamaIndex · frases (128 tokens) | 16 | 98 | 115 | 0 % |
| C LlamaIndex · semántico (con tope) | 11 | 116 | 241 | 0 % |
| C LlamaIndex · jerárquico (hojas) | 18 | 92 | 116 | 0 % |

El impacto real en la calidad de la recuperación (hit rate, MRR) se mide en la **fase 5** con el
mismo corpus y un golden dataset.

## 5. Recomendación para Genaipocs

- **Conocimiento interno** (operaciones, soporte, partners): **carril A en AWS** (Bedrock Knowledge
  Base sobre S3). Producción en AWS, menor tiempo hasta valor y sin servidores que operar; el volumen
  es pequeño y el lock-in, aceptable.
- **Producto público de alta escala** (búsqueda y asistente para unos 300 M de usuarios): **carril B**.
  Control fino del troceo y los metadatos (idiomas, ciudades, categorías), coste predecible, ingesta
  incremental idempotente y sin huecos, y portabilidad. En AWS: SQS + S3 Vectors, o OpenSearch si la
  búsqueda híbrida lo exige (decisión de la fase 4 con datos).
- **Carril C** como **laboratorio**: probar estrategias de troceo y retrieval avanzadas
  (jerárquico, auto-merging) antes de llevarlas al carril B o descartarlas.
- **GCP** (pasada 3.G): como segunda nube o para una unidad de negocio que ya viva allí, el
  carril B con Pub/Sub + Agent Retrieval es el mismo código con otros adaptadores. El carril A
  (RAG Engine) solo compensa con uso continuado: su nivel Basic se paga por horas aunque nadie
  pregunte, y su filtro por metadatos aún está en preview (la ACL exige un corpus por nivel).

## 6. Resultados en Azure (18-10-2026)

Corpus congelado de evals (116 documentos) **clasificado con ACL explícita**
(`scripts/classify_corpus.py`: 114 `public`, 2 `internal`). Foundry y Service Bus en
`swedencentral`; AI Search **Basic en `francecentral`** (Sweden, West y North Europe no admiten
servicios nuevos de AI Search por alta demanda). Entra ID en todo, sin claves.

| Medida | Carril A · Gestionado (indexer + skillset) | Carril B · SDK nativo (Service Bus + worker) |
|---|---|---|
| Ingesta completa | 116 docs → **118 chunks** (páginas de 2 000 caracteres); 10 s en el servicio, 36 s con la subida de blobs | 116 docs → **131 chunks** (frases, 80 palabras); 7,6 s en el worker, 25 s de extremo a extremo; 0 reintentos, 0 en DLQ |
| Republicar sin cambios | **0** procesados tras el arreglo (antes, 116 de 116: ver hallazgos); 1 documento cambiado = 1 procesado | **0** embeddings: 116 `unchanged` por el hash del ledger |
| 1 documento modificado | — | **1** embedding; solo se reindexa ese documento |
| Latencia de consulta (p50 / p95) | 165 ms / 694 ms (la p95 es la primera, en frío); AI Search vectoriza la consulta dentro de Azure | 205–213 ms / 227–270 ms; el cliente embebe en Suecia y busca en Francia |
| Coste de la ingesta | Céntimos de céntimo en embeddings (~12 K tokens); el indexer va incluido en Basic | Igual; Service Bus por operación (~0) |
| Coste fijo | AI Search Basic ~0,10 $/h mientras existe (efímero, `search_enabled`) | El mismo servicio de AI Search |

**Calidad (muestra de 5 preguntas):** ambos carriles devuelven el documento esperado en 4 de 5.
En "¿es accesible el recinto en silla de ruedas?", A devuelve una guía de recinto (pública) y B el
manual interno (`handbook`): la búsqueda vectorial cruda no aplica ACL. Por eso el servicio de
retrieval de la fase 4 filtra por ACL en el servidor antes del top-k. La comparación rigurosa se
hace con el golden dataset (fase 5).

### Hallazgos en la nube

| Hallazgo | Causa | Solución |
|---|---|---|
| Carril A: el indexer terminaba `success` con **0 chunks** (232 avisos) | Con `parsingMode=markdown` y `oneToOne`, el texto queda en `/document/document_content`, no en `/document/content`; el SplitSkill no recibía nada | Entrada del SplitSkill corregida (`MARKDOWN_TEXT_SOURCE`) y test de regresión. Un indexer en verde no prueba nada: hay que contar los documentos del índice |
| Carril A: el indexer reprocesaba todos los blobs aunque no cambiaran | Resuelto (18-10-2026). No era el indexer: era **nuestro script**, que resubía los 116 blobs con `overwrite=True`; resubir cambia la fecha de modificación, que es lo que usa el indexer para detectar cambios. Medido: relanzar el indexer sin subir nada procesa 0. Además, la marca de agua va ~30 s por detrás del inicio de cada ejecución, así que un blob subido justo antes se procesa dos veces | `managed_ingestion.py` solo sube si cambia el MD5 del contenido o los metadatos (`needs_upload`). Validado: sin cambios = 0 subidos y 0 procesados; 1 cambio = 1 y 1. Igual que el ledger del carril B: la idempotencia es responsabilidad de quien publica |
| Avisos `Unclosed client session` en el indexer | Los adaptadores de AI Search y Service Bus no cerraban la credencial asíncrona que creaban, y la composición no cerraba el almacén | Cada adaptador cierra lo que crea y `open_pipeline` cierra el almacén de la nube |
| 58 avisos de proyección en el carril A | Documentos sin `category` o `city` en los metadatos del blob | Benignos: el campo queda vacío |
| AI Search no se puede crear en `swedencentral` | `InsufficientResourcesAvailable`: región de alta demanda | `search_location = "francecentral"`; Foundry y el resto siguen en Suecia |

Pendiente: AWS (Bedrock KB + S3 Vectors y SQS). El coste real de Azure con Cost Management se midió
el 20-10-2026: indexar cuesta céntimos y lo que pesa es AI Search por horas
([checkpoint 8→9](fase-9-8-checkpoint.md#6-coste-real-cost-management-1720-de-octubre)).

## 7. GCP (pasada 3.G)

**Objetivo:** la misma ingesta en la tercera nube: Pub/Sub delante de los carriles B y C,
embeddings de Gemini, Agent Retrieval (antes Vector Search 2.0) como almacén del carril B y RAG
Engine como carril A. Coste 0: todo se prueba en local (emulador y dobles).

| Subfase | Commit | Qué |
|---|---|---|
| 3.G1 | `6125727` | `PubSubMessageBus` en el contrato de brokers, `INDEXER__BROKER=pubsub` y `pubsub.tf` |
| 3.G2 | `7de9010` | `GeminiEmbedding`, `AgentRetrievalVectorStore` (carril B), `vector_search.tf` y `indexer.forget_ledger` |
| 3.G3 | `6fe7e9f` | RAG Engine (carril A) con un corpus por ACL, `managed_ingestion.py gcp`, `lane_a.tf` y carril C con Gemini |
| Cierre | `37e935f` | Estado en `AGENTS.md` y `README.md`, lección aprendida |

Resultados: solo locales (emulador de Pub/Sub y dobles construidos desde la documentación; suite
completa en verde). Las medidas reales están en [pendientes](pendientes-cloud.md#fase-3-gcp) y se
anotarán aquí, como los [resultados en Azure](#6-resultados-en-azure-18-10-2026).

### Verificación previa (15-11-2026)

| Comprobado | Resultado | Consecuencia |
|---|---|---|
| Emulador de Pub/Sub con *dead-letter* | Funciona: la suscripción con DLQ y `retry_policy` se crea, `delivery_attempt` llega 1…5 y el mensaje aterriza en la DLQ con los atributos `CloudPubSubDeadLetterSource*` | Contrato completo en local y en la CI, sin dobles (el plan preveía un doble) |
| Mínimo de entregas | `max_delivery_attempts` va de 5 a 100 | El contrato tiene un máximo por broker (3 en el resto, 5 en Pub/Sub) |
| Clientes asíncronos | `google.pubsub_v1` 2.43 trae `PublisherAsyncClient`/`SubscriberAsyncClient`, pero **no leen `PUBSUB_EMULATOR_HOST`** (solo la librería de alto nivel) | Canal gRPC sin TLS construido a mano con `PUBSUB__EMULATOR_HOST` |
| Vector Search 2.0 | **GA** desde el 03-03-2026 y renombrado **Agent Retrieval**: *collections* de objetos JSON, filtros tipo `$eq`, texto completo e híbrida con RRF; `europe-west4`; `google_vector_search_collection` en el provider 8.11; SDK `google-cloud-vectorsearch` 0.11 | **Cambio de plan:** carril B con Agent Retrieval en lugar de Vector Search 1.0 (índice + endpoint con VMs por hora); decidido con Sergio |
| RAG Engine en Python | `vertexai.rag` avisa de que está **obsoleto**: migrar a `agentplatform.Client(...).rag` (incluido en `google-cloud-aiplatform` 2.7, con versión `aio`) | La 3.G3 usa `agentplatform` |
| RAG Engine, coste | `RagManagedDb` Basic = Spanner Enterprise de 100 PU con backup; el nivel `Unprovisioned` lo apaga | `rag_engine_enabled` efímero (3.G3) |
| Embeddings | `gemini-embedding-001` (hasta 3072 dimensiones, `task_type`); `gemini-embedding-2` parece **ignorar** `task_type` | Se mantiene 001 a 1024 (3.G2) |

### 7.1 Pub/Sub en el contrato de brokers (3.G1)

```powershell
docker compose --profile pubsub up -d
uv run pytest -m integration packages/genaipocs_core/tests/integration/test_message_bus_contract.py -k pubsub
# Indexer de extremo a extremo con el emulador (en .env o en el shell):
#   INDEXER__BROKER=pubsub, PUBSUB__EMULATOR_HOST=127.0.0.1:8085
uv run python -m indexer.producer --limit 20 ; uv run python -m indexer.producer --poison
uv run python -m indexer.worker
```

[`adapters/pubsub.py`](../packages/genaipocs_core/src/genaipocs_core/adapters/pubsub.py) cumple el
mismo `MessageBusPort` que los otros tres. Lo que cambia frente a una cola:

```mermaid
flowchart LR
  P["Productor"] --> T["Tema"]
  T --> SW["Suscripción .worker"]
  SW --> W["Worker"]
  SW -->|"5 entregas agotadas"| D["Tema .dlq"]
  W -->|"error permanente"| D
  D --> SD["Suscripción .dlq"]
```

| Concepto | Service Bus | SQS | Pub/Sub |
|---|---|---|---|
| Dónde viven los mensajes | Cola | Cola | **Suscripción** (el tema no guarda nada; sin suscripción, el mensaje se pierde) |
| Competing consumers | Varios receptores de la cola | Varios receptores de la cola | Varios receptores de la **misma suscripción** `<tema>.worker` |
| Máximo de entregas | `MaxDeliveryCount` | `maxReceiveCount` (redrive) | `max_delivery_attempts` (5 a 100) en la dead-letter policy |
| Número de entrega | `delivery_count + 1` | `ApproximateReceiveCount` | `delivery_attempt` (solo con dead-letter policy; aproximado en la nube) |
| Reintento | `abandon` (inmediato) | Ampliar la visibility timeout | **Nack** (`modifyAckDeadline` a 0) + `retry_policy` de la suscripción |
| Error permanente | `dead_letter_message` | Copiar a la DLQ y borrar | Publicar en el dead-letter topic y confirmar |
| DLQ | Subcola integrada | Otra cola | Otro **tema con su suscripción** (si no, lo muerto se descarta) |
| Contexto de traza | Propiedades de aplicación | Atributos | Atributos |

Decisiones:

- **Nombres iguales al topic lógico**: Pub/Sub admite puntos, así que el tema es
  `knowledge.documents` (como en RabbitMQ y Service Bus), la suscripción de los workers
  `knowledge.documents.worker` y la DLQ `knowledge.documents.dlq`. No hace falta prefijo: el
  proyecto ya aísla el entorno.
- **El adaptador se niega a consumir sin dead-letter policy**: sin ella, `delivery_attempt` vale 0
  y un mensaje envenenado gira para siempre. Es la misma regla que en SQS sin redrive policy.
- **El backoff lo fija la infraestructura** (`retry_policy`), no la app, como el máximo de entregas en
  SQS y Service Bus. Con el emulador, el adaptador hace de Terraform (`EmulatorTopology`: declara
  tema, DLQ, su suscripción y la de los workers, con backoff de 0 a 1 s).
- **Cliente generado asíncrono y *pull* unario**, sin hilos. El *streaming pull* de la librería de
  alto nivel (renovación automática del plazo de ack, *flow control*) es lo que usaría con mucho
  volumen; aquí manda la paridad con los otros adaptadores. Límite conocido: un handler que tarde
  más que el plazo de ack (60 s) provoca una reentrega; el ledger lo hace inocuo (idempotencia).
- **Primero publicar en la DLQ y después confirmar**: si algo falla entre medias, el mensaje se
  duplica en la DLQ, nunca se pierde.

[`infra/terraform/gcp/pubsub.tf`](../infra/terraform/gcp/pubsub.tf): tema, DLQ con suscripción de 7
días, suscripción de los workers (ack de 60 s, 5 entregas, backoff de 10 a 300 s) y ninguna caduca
(por defecto, una suscripción sin actividad se borra a los 31 días). Permisos **por recurso**:

- El **agente de servicio de Pub/Sub** necesita *publisher* en la DLQ y *subscriber* en la
  suscripción. Sin ellos, la dead-letter policy existe pero no mueve nada.
- La app tiene *publisher* en el tema y la DLQ, *subscriber* en la suscripción y *viewer* para leer
  su dead-letter policy (`roles/pubsub.subscriber` no incluye `subscriptions.get`).

**Resultados (local, emulador; embeddings `hashing`):**

| Prueba | Resultado |
|---|---|
| Contrato del puerto con Pub/Sub (entrega, traza fuera del cuerpo, reintento, DLQ al agotar, DLQ directa) | 5 de 5 en ~10 s; la DLQ llega tras las entregas 1, 2, 3, 4 y 5 |
| Indexer de extremo a extremo: productor → Pub/Sub → worker → pgvector | 20 de 20 indexados en la primera entrega |
| Republicar los mismos 20 | 20 `unchanged` (0 embeddings): la idempotencia sigue en el ledger, no en el broker |
| Mensaje envenenado (`--poison`) | Directo a la suscripción `<tema>.dlq` con `dead_letter_reason` y sin reintentos |

### 7.2 Embeddings de Gemini y carril B con Agent Retrieval (3.G2)

```powershell
# Con coste (pendientes-cloud.md): vector_search_enabled = true, apply y después
uv run python -m indexer.forget_ledger gcp_vector_search   # colección nueva = ledger olvidado
# Worker con INDEXER__EMBEDDINGS=gcp e INDEXER__VECTOR_STORE=gcp_vector_search
uv run python -m indexer.producer --source data/synthetic/knowledge-classified.jsonl
```

**Embeddings** ([`gemini_embeddings.py`](../packages/genaipocs_core/src/genaipocs_core/adapters/gemini_embeddings.py),
`INDEXER__EMBEDDINGS=gcp`): `gemini-embedding-001` a 1024 dimensiones, como `text-embedding-3-small`
y Titan v2, para que el esquema sea el mismo en las tres nubes.

| | Azure OpenAI | Titan v2 | Gemini |
|---|---|---|---|
| Dimensiones | `dimensions=1024` (Matryoshka) | `dimensions=1024` | `output_dimensionality=1024` (Matryoshka, de 3072) |
| Documento ≠ consulta | No | No | **Sí**: `RETRIEVAL_DOCUMENT` en `embed_texts`, `RETRIEVAL_QUERY` en `embed_query` |
| Normalizados | Sí | `normalize=True` | Solo garantizado a 3072: **se normalizan aquí** (L2) |
| Lote | 2048 textos | 1 (en paralelo acotado) | 250 textos y 20 000 tokens; la REST dice que 001 admite 1 (`GEMINI__EMBEDDING_BATCH_SIZE`, se confirma en la nube) |

El cliente de `google-genai` se comparte con el chat (`gemini.gemini_client`), y los errores se
traducen igual (429 → `LLMRateLimitError`). Un vector con dimensiones distintas de las pedidas es un
error, no un dato: corrompería el índice en silencio. El nombre del modelo entra en
`pipeline_version` (`gcp:gemini-embedding-001-1024`): cambiar de nube obliga a reindexar.

**Almacén** ([`gcp_vector_search.py`](../packages/genaipocs_core/src/genaipocs_core/adapters/gcp_vector_search.py),
`INDEXER__VECTOR_STORE=gcp_vector_search`): una *collection* de Agent Retrieval guarda objetos JSON
con sus vectores. Se parece más a S3 Vectors (filtros `$eq`/`$and`, pago por uso) que a Vector
Search 1.0, donde el índice solo guardaba vectores y había que desplegar un endpoint con VMs.

| Problema | Resolución |
|---|---|
| IDs RFC1035 (1-63 caracteres, minúsculas, empieza por letra): `policy-x-es::0003` no vale | `object_id`: `c` + 32 hex del SHA-256, determinista; el id original viaja en `chunk_id` (en AI Search, base64 por la misma razón) |
| No hay *upsert* | Crear en lote; si alguno existe (`AlreadyExists`), crear o reemplazar uno a uno. Vale tanto si el lote es atómico como si no (a confirmar en la nube) |
| Borrar lo que ya no existe da `NotFound` | Borrado idempotente: se cae a uno a uno ignorando `NotFound` (reintentos del worker) |
| `Struct` de protobuf devuelve los números como `float` | Metadatos completos también en `metadata_json`, como en AI Search |
| La búsqueda devuelve **distancia** coseno | `score = 1 - distancia`, como en S3 Vectors |
| Filtros solo sobre campos declarados | Los mismos 8 filtrables que AI Search, como texto, en el `data_schema` de la colección; uno no declarado es un `ValueError` |

[`vector_search.tf`](../infra/terraform/gcp/vector_search.tf): colección con `vector_schema`
(`embedding`, 1024, **sin** `vertex_embedding_config`: si la colección embebiera por su cuenta
sería el carril A) y `data_schema` en JSON Schema, detrás de `vector_search_enabled` (efímera, como
AI Search). Sin índice ANN: para ~150 chunks basta la búsqueda exacta y el índice añade coste de
capacidad. El rol `roles/vectorsearch.dataObjectWriter` va a nivel de proyecto (el provider no
tiene IAM por colección) y solo mientras la colección existe.

**`indexer.forget_ledger`:** el ledger describe lo indexado en cada destino. Si la colección se
recrea vacía, el worker vería "sin cambios" y la dejaría vacía (en AI Search lo resuelve
`provision_search_index.py --apply`; aquí la colección la crea Terraform).

**Resultados:** solo locales (dobles construidos desde la documentación y tipos reales del SDK
`google-cloud-vectorsearch` 0.11.6); la ingesta real, el coste y la latencia, en
[pendientes](pendientes-cloud.md#fase-3-gcp).

### 7.3 Carril A con RAG Engine y carril C con Gemini (3.G3)

```powershell
uv run python scripts/managed_ingestion.py gcp --source data/synthetic/knowledge-classified.jsonl          # dry-run
# Con coste (pendientes-cloud.md): rag_engine_enabled = true, apply, salidas al .env y después
uv run python scripts/managed_ingestion.py gcp --source data/synthetic/knowledge-classified.jsonl --apply
```

[`gcp_rag_engine.py`](../packages/genaipocs_core/src/genaipocs_core/adapters/gcp_rag_engine.py) sigue
el patrón de Bedrock KB: el código sube el corpus a un bucket y pide la importación; RAG Engine
trocea (fijo, 300 tokens con 60 de solape, como Bedrock), embebe y guarda en `RagManagedDb`. Usa el
cliente `agentplatform.Client(...).aio.rag`, cuyo `import_files` ya espera a que termine la
operación y devuelve importados, omitidos y fallidos.

| Decisión | Por qué |
|---|---|
| **Un corpus por nivel de ACL** (`public`, `internal`), con el prefijo `gs://<bucket>/<acl>/` | El filtro por metadatos de RAG Engine está en **preview** (`v1beta1`, expresiones CEL, no disponible en modo *serverless*) y hay informes de que se ignora. Si falla, un cliente vería el manual interno. Separar los datos es una garantía que no depende de una función en preview; el coste es elegir el corpus al preguntar (4.G2) |
| La ACL sale del documento o, si falta, de `domain.retrieval.classify_acl`; una ACL desconocida es un error | La misma fuente de verdad que en local y en las otras nubes; cerrado por defecto |
| Subir solo si cambian el MD5 o los metadatos | La lección del carril A de Azure: resubir todo hace reprocesar todo. Cloud Storage ya guarda el MD5 (`Blob.md5_hash`, base64): no hay que calcular nada en el bucket |
| **`prune` propio**, después de importar | Quitar un objeto del bucket no borra su `RagFile`. Además, un documento que pasa de público a interno se importa en el corpus nuevo y solo después se borra del viejo: nunca desaparece, y nunca se queda en el público |
| Bucket siempre; RAG Engine efímero | El bucket cuesta ~0 y conserva la idempotencia entre sesiones. El nivel Basic (Spanner de 100 PU) se paga por horas: `rag_engine_enabled = false` lo pasa a `Unprovisioned`, que **borra los datos** (se reimporta en la siguiente sesión, como AI Search) |

[`lane_a.tf`](../infra/terraform/gcp/lane_a.tf): bucket (acceso uniforme, sin acceso público),
`google_vertex_ai_rag_engine_config` siempre gestionado (Basic o `Unprovisioned` según la variable,
para que apagar sea explícito), un corpus por ACL con KNN y `gemini-embedding-001` y permisos:

- El **agente de servicio de RAG Engine** lee el bucket. Se crea con el primer corpus, así que su
  permiso depende de los corpus.
- La app sube, lista y borra objetos y, además, necesita `storage.buckets.get` y
  `resourcemanager.projects.get`: `import_files` comprueba que el bucket es del proyecto (contra el
  *bucket squatting*) y, si no puede, no da un 403, sino "el bucket no pertenece al proyecto".

**Carril C:** LlamaIndex usa el mismo `EmbeddingPort` a través de `PortEmbedding`, así que
`INDEXER__ENGINE=llamaindex` con `INDEXER__EMBEDDINGS=gcp` funciona sin código nuevo. Un test fija
que el puente llama a `embed_texts` para los nodos y a `embed_query` para la consulta: con Gemini,
mezclarlos rompería la asimetría `RETRIEVAL_DOCUMENT`/`RETRIEVAL_QUERY` sin ningún error visible.

### 7.4 Comparativa del carril A en las tres nubes

| | Azure (indexer + skillset) | AWS (Bedrock KB) | GCP (RAG Engine) |
|---|---|---|---|
| Origen | Blob Storage | S3 | Cloud Storage |
| Troceo | SplitSkill (páginas) | Fijo, semántico o jerárquico | Fijo (o parser de layout/LLM con coste) |
| Almacén | Índice de AI Search | S3 Vectors | `RagManagedDb` (Spanner gestionado), Vector Search o Pinecone |
| Metadatos y ACL | Campos del índice, filtro OData | Sidecar `.metadata.json`, filtro en `Retrieve` | Filtro CEL en **preview** → un corpus por ACL |
| Incremental | Marca de agua del indexer | Ingestion job (altas, cambios y borrados) | `import_files` omite lo importado; los borrados, con `prune` |
| Coste fijo | AI Search Basic (~70 €/mes) | ~0 | Spanner de 100 PU por horas (nivel Basic) |
| Apagar | `search_enabled = false` | — | `Unprovisioned` (borra los datos) |

### 7.5 Decisiones y límites de la pasada

- **Las tres nubes, el mismo caso de uso**: `DocumentIndexer`, el ledger, la cola y el troceo no
  han cambiado. GCP son cuatro adaptadores (Pub/Sub, embeddings, Agent Retrieval, RAG Engine) y sus
  `.tf`.
- **Lo que la verificación previa cambió**: Agent Retrieval en vez de Vector Search 1.0,
  `agentplatform` en vez de `vertexai.rag`, el emulador de Pub/Sub sí soporta *dead-letter* (sin
  dobles) y la ACL del carril A por partición.
- **Límites conocidos**: el lote real de `gemini-embedding-001`, la atomicidad de `batch_create` de
  Agent Retrieval, si `import_files` vuelve a importar un objeto **modificado** con la misma ruta y si
  RAG Engine admite `gemini-embedding-001` en `europe-west4` están sin confirmar: van a
  [pendientes](pendientes-cloud.md#fase-3-gcp) con su forma de comprobarlo.

## 8. Paridad (pasada 3.P)

**Objetivo:** las tres **ampliaciones** de la ingesta que ninguna nube tenía
([conectores candidatos §2.2](conectores-candidatos.md#pasada-p)), iguales en Azure, AWS y GCP:
**parsing gestionado** (PDF y tablas antes del troceo), **eventos "documento publicado"** (el
bucket avisa y el índice lo sigue, sin que nadie publique comandos) y un **log tipo Kafka** (que
se puede releer) como alternativa a la cola. El caso de uso `DocumentIndexer`, el ledger y el
contrato de brokers no cambian. Coste 0: dobles, el AWS Emulator y el emulador de Event Hubs; lo
real va a [pendientes](pendientes-cloud.md#fase-3-paridad).

| Subfase | Commit | Qué |
|---|---|---|
| 3.P1 | `dce1efc` | *Claim-check*: el mensaje lleva la ruta del objeto (`source_uri`); orígenes `file://`, S3, Blob y Cloud Storage; parser local (Markdown, texto, HTML con tablas) |
| 3.P2 | `7e549d0` | Parsers gestionados (Document Intelligence, Bedrock Data Automation, Layout Parser) con el mismo Markdown, caché de parseo en PostgreSQL y troceo de tablas |
| 3.P3 | `de41b30` | Terraform del parsing en las tres nubes (`document_parsing_enabled`) |
| 3.P4 | `4909267` | Avisos de Event Grid, EventBridge y Cloud Storage → acción `sync`; E2E en el AWS Emulator |
| 3.P5 | `88cf0d1` | Terraform de los eventos (`document_events_enabled`); `apply` real en el AWS Emulator |
| 3.P6 | `adb319f` | Adaptador Kafka (`confluent-kafka`), emulador de Event Hubs y relectura del log (`indexer.replay`) |
| 3.P7 | `3c91485` | Terraform del log (Event Hubs, MSK Serverless, Managed Kafka; `event_log_enabled`) y Kafka sin claves (OAUTHBEARER) |

```mermaid
flowchart LR
  ED["Editor"] -->|"sube o borra"| BK[("Bucket<br/>de documentos")]
  BK -->|"aviso del objeto"| Q[["Cola o log<br/>knowledge.documents"]]
  PR["producer --uri"] -->|"comando con la ruta"| Q
  Q --> W["Worker<br/>(DocumentIndexer)"]
  W -->|"descarga"| BK
  W -->|"PDF y tablas"| P["Parser gestionado<br/>(con caché)"]
  W -->|"chunks"| VS[("Vector store")]
```

### 8.1 Verificación previa (07-12-2026)

| Comprobado | Resultado | Consecuencia |
|---|---|---|
| Document Intelligence y Content Understanding | Content Understanding no tiene nivel gratuito; Document Intelligence F0 da 500 páginas al mes (solo las dos primeras de cada documento) | `prebuilt-layout` con salida Markdown en una cuenta `FormRecognizer` F0 propia en `swedencentral` |
| Bedrock Data Automation | Tiene API **síncrona** (`invoke_data_automation`, bytes en línea) además de la asíncrona por S3; perfil `eu.data-automation-v1` | Sin bucket intermedio (cambio frente a lo previsto); Textract solo como contraste |
| Provider `aws` | `aws_bedrockdataautomation_project` pide la 6.72 o superior | Subida a `~> 6.72` (6.75.0), aprobada por Sergio |
| Layout Parser de Document AI | La v1.0 es la estable en `eu`; la v1.6 solo existe en `global` | Procesador en `eu` con la versión por defecto (`DOCUMENTS__GCP_PROCESSOR_VERSION` vacío) |
| Eventarc frente a notificación de Cloud Storage | Eventarc entrega por *push* (Cloud Run, Workflows); el worker consume por *pull* | **Cambio del plan:** notificación `JSON_API_V1` a Pub/Sub, el equivalente real de Event Grid → Service Bus y EventBridge → SQS |
| `confluent-kafka` 2.16 | `AIOProducer` no admite cabeceras en modo batch, y la traza viaja en ellas | Producer y Consumer síncronos en `asyncio.to_thread` |
| Emulador de Event Hubs 2.2.1 | Kafka en el 9092 con `SASL_PLAINTEXT` + `PLAIN` (`$ConnectionString`); temas fijos en `config.json`; anuncia `localhost` | Perfil `eventhubs` con Azurite propio; `broker.address.family=v4`; EULA aceptada por Sergio (solo local) |
| APIs de temas de MSK (`CreateTopic`, `aws_msk_topic`) | Solo para clústeres **provisionados** | En MSK Serverless, temas con `scripts/provision_kafka_topics.py` (AdminClient, dry-run) |
| MSK Serverless y GCP Managed Kafka | Solo accesibles desde la VPC; cobran por horas | Privados y **efímeros** (regla de coste de `AGENTS.md`); Event Hubs Standard es el único que se prueba desde el portátil |

### 8.2 3.P1–3.P3 · Claim-check y parsing gestionado

```powershell
uv run python -m indexer.producer --documents data/documents     # claim-check local (file://)
uv run pytest -k "document_loader or document_parsers"          # orígenes, parsers, paridad de tablas
cd infra/terraform/aws ; terraform test                          # también azure y gcp
```

| Pieza | Dónde |
|---|---|
| Puertos `DocumentSourcePort` y `DocumentParserPort` | `genaipocs_core/ports/documents.py` |
| Caso de uso `DocumentLoader` (descarga, parsea, convención de ruta) | `application/ingestion/documents.py` |
| Orígenes `file://` (confinado a `DOCUMENTS__LOCAL_ROOT`), S3, Blob y Cloud Storage | `adapters/document_sources.py` |
| Parser local y `CachingDocumentParser` | `adapters/document_parsers.py` |
| Document Intelligence, BDA y Layout Parser | `adapters/azure_document_intelligence.py`, `adapters/bedrock_data_automation.py`, `adapters/gcp_layout_parser.py` |
| Fábrica (`DOCUMENTS__PARSER=local\|azure\|aws\|gcp`) | `adapters/documents_factory.py` |
| Caché de parseo (migración 0009, `parsed_documents`) | `adapters/postgres/parse_cache.py` |
| Documentos de ejemplo (PDF de 2 páginas con tablas, HTML y Markdown) | `data/documents/` |
| Terraform (`document_parsing.tf`) | `infra/terraform/{aws,azure,gcp}` |

- **Claim-check**: el mensaje deja de llevar el texto y lleva `source_uri`. La convención es la
  misma en las tres nubes y en local: `<doc_type>/<id>.<ext>`, metadatos del objeto codificados por
  porcentaje y, sin `acl`, la decide `classify_acl`. Cada origen solo acepta **su** bucket o
  contenedor (control de *confused deputy*: una URI de otro bucket va a la DLQ).
- **El mismo Markdown en las tres nubes**: las tablas HTML de Document Intelligence, el
  `standardOutput` de BDA y el árbol de bloques del Layout Parser se normalizan a Markdown. Un
  **test de paridad** exige la misma tabla de la guía de recinto en las tres.
- **Caché de parseo** (clave parser + sha256 del fichero): el ledger solo deduplica después de
  parsear, así que sin la caché cada reentrega de un PDF volvería a pagar el servicio.
- **Troceo de tablas**: el `SentenceChunker` cortaba entre filas y dejaba la cabecera en otro
  chunk. Ahora agrupa filas y **repite la cabecera** en cada grupo; sin tablas trocea igual que
  antes, por eso `pipeline_version` no cambia.
- **Terraform** (todo apagado): Azure, cuenta `FormRecognizer` F0 sin claves (`di-<caf>`) y rol
  `Cognitive Services User`; AWS, proyecto BDA `SYNC` (Markdown, sin campos generativos) y política
  `bedrock:InvokeDataAutomation` sobre el proyecto y el perfil de las seis regiones a las que
  enruta; GCP, Layout Parser en `eu` y `roles/documentai.apiUser` para la app.

### 8.3 3.P4–3.P5 · Eventos "documento publicado"

```powershell
uv run pytest services/indexer/tests/test_storage_events.py      # avisos de las tres nubes, sin red
docker compose --profile aws up -d
uv run pytest -m integration services/indexer/tests/test_storage_events_emulator.py
```

| Nube | Aviso | Camino | Terraform (`document_events.tf`) |
|---|---|---|---|
| Azure | Event Grid (CloudEvents y esquema propio) | Blob → system topic → Service Bus | Contenedor `documents`, system topic con identidad del sistema, `Azure Service Bus Data Sender` sobre la cola, filtro por contenedor (Service Bus sin SAS) |
| AWS | EventBridge `aws.s3` `Object Created/Deleted` | S3 → EventBridge → SQS | Bucket propio con `eventbridge = true`, regla → `knowledge-documents`, política de cola con `aws:SourceArn`, `s3:GetObject` para el worker |
| GCP | Notificación `JSON_API_V1` (`storage#object`) | Cloud Storage → Pub/Sub | Bucket con `force_destroy = false`, FINALIZE/DELETE/METADATA_UPDATE, publisher para el agente de Cloud Storage, lectura para la app |

- **Acción `sync`**: el aviso solo dice **dónde mirar**. Si el objeto existe se indexa y si no, se
  retira. Así el índice sigue al bucket aunque los avisos lleguen desordenados o repetidos, y la
  sobrescritura de GCS (FINALIZE + DELETE) no borra el documento.
- Carpetas, sidecars `.metadata.json` y tipos ajenos se **ignoran** (registro en el log); rutas
  fuera de la convención o de otro bucket van a la **DLQ**.
- **E2E real** en el AWS Emulator con el adaptador SQS de producción: subir indexa, borrar retira y
  la DLQ queda vacía. Va en el job `aws-emulator` de la CI, junto con el `apply` real del Terraform.
  Azure y GCP no tienen emulador de sus avisos: se usan muestras de la documentación
  (`services/indexer/tests/storage_events/`), que se sustituirán por avisos reales.

### 8.4 3.P6–3.P7 · Log tipo Kafka

```powershell
docker compose --profile eventhubs up -d                         # emulador 2.2.1 (EULA) + Azurite
uv run pytest -m integration -k kafka                           # contrato de brokers y relectura
uv run python -m indexer.replay --group replay-1                # reconstruir un índice desde el log
uv run python scripts/provision_kafka_topics.py [--apply]        # temas en MSK Serverless (dry-run)
```

| Pieza | Dónde |
|---|---|
| `KafkaMessageBus` (`INDEXER__BROKER=kafka`, `KAFKA__*`) | `adapters/kafka.py` |
| OAUTHBEARER sin claves (`KAFKA__OAUTH_PROVIDER=azure\|aws\|gcp`) | `adapters/kafka_auth.py` |
| Relectura con un grupo nuevo | `services/indexer/src/indexer/replay.py` |
| Temas del emulador | `infra/local/eventhubs/config.json` |
| Terraform (`event_log.tf`) | `infra/terraform/{aws,azure,gcp}` |

- **Cola frente a log**: en una cola el mensaje desaparece al confirmarlo; en un log se queda
  (7 días aquí) y cada grupo de consumidores lleva su propio *offset*. Un grupo nuevo con
  `earliest` **relee** todo: `indexer.replay` reconstruye un índice (otro modelo de embeddings,
  otro troceo) sin pedir a nadie que republique.
- **Lo que Kafka no da y pone el cliente**: el commit del *offset* va **después** del handler (al
  menos una vez), los reintentos con espera creciente y la DLQ `<tema>.dlq` con su origen
  (`tema/partición/offset`). La clave de partición `document_id` da **orden por documento**, lo que
  resuelve la carrera entre dos `sync` del mismo documento que una cola no garantiza.
- **Un adaptador, tres nubes**: Event Hubs, MSK y Managed Kafka hablan el protocolo Kafka; solo
  cambian el `bootstrap` y el token. Azure, Entra ID para `https://<namespace>/.default` (9093);
  AWS, el firmador oficial `aws-msk-iam-sasl-signer-python` (9098); GCP, el token de Google
  envuelto en el formato de su servidor de tokens (`cabecera.carga.access_token` en base64url).
- **Terraform** (todo apagado): Event Hubs Standard sin SAS ni autoinflado, temas
  `knowledge.documents` (2 particiones) y `.dlq` (1) con 7 días, roles Data Sender/Receiver; MSK
  Serverless con IAM, privado en la VPC por defecto, políticas del worker y del admin; Managed Kafka
  mínimo (3 vCPU, 3 GiB) privado en la subred `default`, `google_managed_kafka_topic` y
  `roles/managedkafka.client`.

### 8.5 Resultados (local, coste 0)

| Verificación | Resultado |
|---|---|
| `pytest` (ruff y mypy en verde) | 2027 pasados, 12 saltados (1958 al empezar la pasada) |
| Paridad de tablas de los tres parsers (dobles con la forma documentada) | La misma tabla de la guía de recinto en las tres |
| Worker real (RabbitMQ + pgvector, 3.P1–3.P2) | Markdown y HTML indexados; republicar = `unchanged`; la tabla de comisiones entera y con cabecera en un chunk; el PDF a la DLQ con el parser local |
| E2E S3 → EventBridge → SQS → worker (AWS Emulator) | Subir indexa, borrar retira, DLQ vacía |
| Contrato de brokers con Kafka (emulador de Event Hubs) | 6 de 6, como RabbitMQ, SQS, Service Bus y Pub/Sub |
| Worker real con `INDEXER__BROKER=kafka` | 2 documentos indexados, el PDF a la DLQ y los borrados en orden |
| `terraform test` | AWS 32 + 7 contra el AWS Emulator, Azure 31, GCP 41 |

### 8.6 Comparativa de las tres nubes

| Necesidad | Azure | AWS | GCP |
|---|---|---|---|
| Parsing con layout | Document Intelligence `prebuilt-layout` (F0: 500 páginas al mes) | Bedrock Data Automation (síncrona hasta pocas páginas; asíncrona por S3) | Document AI Layout Parser (`eu`) |
| Aviso de objeto publicado | Event Grid (system topic) → Service Bus | S3 → EventBridge → SQS | Notificación de Cloud Storage → Pub/Sub |
| Log tipo Kafka | Event Hubs Standard (público, ~22 $/mes) | MSK Serverless (privado, ~0,75 $/h) | Managed Service for Apache Kafka (privado, ~0,3 $/h con el mínimo) |
| Kafka sin claves | Entra ID (OAUTHBEARER) | IAM (firmador de MSK) | Token de Google (OAUTHBEARER) |
| Temas por IaC | `azurerm_eventhub` | No en Serverless: AdminClient | `google_managed_kafka_topic` |
| Emulador local | Event Hubs (EULA, sin CI) | AWS Emulator (S3, EventBridge, SQS, BDA en IaC) | Pub/Sub (sin Cloud Storage ni sus avisos) |

### 8.7 Decisiones y límites

- **Paridad por normalización**, no por mínimo común: cada parser devuelve su forma y el adaptador
  la lleva al mismo Markdown; el test de paridad es el contrato.
- **`sync` en vez de `upsert`/`delete`** para los avisos: el bucket es la fuente de verdad y el
  aviso solo un "mira aquí". Límite documentado: dos `sync` concurrentes del mismo documento en una
  **cola** pueden cruzarse; con Kafka y la clave `document_id` van en orden.
- **Kafka síncrono en un hilo** por las cabeceras de la traza; cuando `AIOProducer` las admita, se
  puede volver al cliente asíncrono sin cambiar el puerto.
- **Sin emulador en la CI** para Kafka (EULA), como Service Bus: el contrato corre en local con el
  perfil `eventhubs`.
- **MSK Serverless y Managed Kafka, efímeros y desde la VPC**: se validan en las fases 13 y 15
  (desde ECS o Cloud Run); Event Hubs se puede validar ya desde el portátil.

## 9. Pendiente con coste

- Azure: hecho (18-10-2026, [sección 6](#6-resultados-en-azure-18-10-2026)).
- AWS: `terraform apply`, carril B con SQS + Titan v2 + S3 Vectors y carril A con Bedrock KB
  ([pendientes-cloud.md](pendientes-cloud.md)).
- GCP: Pub/Sub real, embeddings de Gemini, Agent Retrieval y RAG Engine, todos efímeros
  ([pendientes de la 3.G](pendientes-cloud.md#fase-3-gcp)).
- Pasada 3.P: parsing real con los tres servicios (céntimos), eventos reales en los tres buckets y
  el log tipo Kafka (Event Hubs desde el portátil; MSK Serverless y Managed Kafka, efímeros y desde
  la VPC en las fases 13 y 15), capturando las respuestas reales para los dobles
  ([pendientes de la 3.P](pendientes-cloud.md#fase-3-paridad)).

## 10. Preguntas y respuestas

Las preguntas técnicas y de negocio/stakeholders de esta fase, con sus respuestas modelo, están en
[preguntas y respuestas · fase 3](preguntas-y-respuestas.md#fase-3).
