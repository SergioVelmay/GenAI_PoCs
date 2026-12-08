# Fase 4 · Retrieval avanzado y servicio RAG

**Objetivo:** un servicio de retrieval y RAG (`services/retrieval`) que recupera con BM25, vector e
híbrida (RRF), reordena, aplica la ACL en el servidor y responde con citas verificables, con el
mismo contrato en los tres carriles (gestionado, SDK nativo y framework) y en las tres nubes.

| Subfase | Commit | Qué |
|---|---|---|
| 4.1 | `78b004a` | Retrieval local y RAG con citas (carril B + FastAPI) |
| 4.2 | `e426802` | Carril C con LlamaIndex y auto-merging local |
| 4.3 | `c1cb588` | SDK de AI Search y Bedrock sin ejecutar nube; sustitución del carril A de Azure |
| Carril A Azure | `a9b9fc1` | Foundry IQ y Agent Service (offline) |
| Composición cloud | `1bd0633` | Composición cloud explícita, rutas `/managed/*` y aprovisionamiento de Foundry IQ |
| 4.G1–4.G3 | `0b3e2c3`, `248d2ba`, `9beaf31` | Pasada GCP ([sección GCP](#gcp-pasada-4g)); cierre en `2209ca2` |
| 4.P1–4.P7 | `03ec47f`…`3de98be` y cierre | Pasada de paridad ([sección Paridad](#paridad-pasada-4p)): retrieval en vivo sobre PostgreSQL y Cosmos DB |

## Arquitectura

```mermaid
flowchart LR
  U["Cliente o agente"] -->|"/search/* y /rag/*"| API["Servicio retrieval"]
  API --> RS["RetrievalService"]
  RS -->|"ACL y filtros del servidor"| RP["RetrievalPort (carriles B y C)"]
  RS -->|"candidatos autorizados"| RR["RerankerPort"]
  RS -.->|"plan validado"| LLM["LLMPort (gateway)"]
  API -->|"/managed/*"| MK["ManagedKnowledgePort (carril A)"]
  RS --> C["Citas verificadas"]
```

| Pieza | Dónde vive | Implementaciones |
|---|---|---|
| Puertos | `ports/retrieval.py` | `RetrievalPort`, `RerankerPort`, `ManagedKnowledgePort` |
| Caso de uso | `application/retrieval.py` | `RetrievalService`: RRF, ACL, filtros, estrategias, parent-child y citas |
| Carril B | `adapters/` | Local (BM25 + hashing), `azure_retrieval.py` (`AzureSearchRetrieval`), `gcp_retrieval.py` (`AgentRetrievalSearch`) y, desde la 4.P1, `postgres/retrieval.py` (`PgRetrieval`: pgvector, Aurora, Flexible Server o AlloyDB). Hasta la 4.P1 AWS no tenía backend propio (S3 Vectors no tiene BM25) |
| Carril C | `adapters/llamaindex_retrieval.py` | `LlamaIndexRetrieval` (BM25, vector, fusión y auto-merging) |
| Rerankers | `adapters/` | Cobertura léxica local, `bedrock_retrieval.py` (`BedrockReranker`), `gcp_retrieval.py` (`VertexRankingReranker`) |
| Carril A | `adapters/` | `foundry_iq.py` (`FoundryIQKnowledge`), `bedrock_retrieval.py` (`BedrockKnowledgeBase`), `gcp_rag_retrieval.py` (`RagEngineKnowledge`), `gcp_agent_search.py` (`AgentSearchKnowledge`) |
| Servicio | `services/retrieval` | `app.py` (FastAPI), `cloud.py` (composición cloud), `compare.py` |
| Aprovisionamiento | `scripts/`, `infra/terraform/` | `provision_foundry_iq.py`; `azure/` (rol de Foundry), `gcp/agent_search.tf` |

## Estado y alcance

**Fase 4 ✅ Hecha*: todo lo local está implementado y probado (carriles A/B/C, composición
cloud explícita, aprovisionamiento en dry-run e IaC validada). Azure se validó en la nube el
18-10-2026 ([resultados](#resultados-en-azure-18-10-2026)); faltan AWS y GCP, con coste y
confirmación ([pendientes](pendientes-cloud.md)).**

Los tests usan adaptadores en memoria y no crean recursos cloud, no invocan modelos, no
regeneran el dataset LARGE ni escriben en PostgreSQL.

Implementado:

- BM25 real con `rank-bm25`, vector local de hashing e híbrida con RRF.
- Filtros exactos por ciudad, evento, idioma, categoría, tipo y documento.
- ACL aplicada antes de seleccionar candidatos; acceso ausente se deniega.
- Reranking local por cobertura de palabras, identificado como baseline no neuronal.
- Parent-child: buscar chunks y devolver el documento padre, sin duplicarlo.
- Planificación de rewrite, HyDE, subpreguntas, router y auto-retrieval sobre `LLMPort`.
- Respuesta extractiva, selección literal asistida por LLM y validación de citas.
- FastAPI con una ruta por estrategia y resolución de fuentes autorizadas.
- Carril C LlamaIndex: BM25Retriever, VectorIndexRetriever y QueryFusionRetriever sobre
  los mismos chunks, embeddings e IDs del carril B.
- AutoMergingRetriever con docstore en memoria y padres autorizados; ratio configurable.
- Lectura SQL real verificada en ambos motores, sin escrituras.
- Comparación reproducible: `uv run python -m retrieval.compare`.
- Carril B Azure: SDK de AI Search para BM25/vector/híbrida y Semantic Ranker opcional,
  prefilter ACL, fuente por ID y rechazo de scores semánticos ausentes.
- Bedrock Rerank, incluido modelo Cohere mediante ARN explícito: mantiene los candidatos
  originales aunque el proveedor devuelva texto alternativo.
- Carril A AWS: SDK de KB Retrieve y RetrieveAndGenerate, filtros ACL, referencias S3
  y validación estricta de spans/cobertura de citas.
- Carril A Azure: Foundry IQ (`retrieve`) y Foundry Agent Service vía MCP (`answer`).
- GCP ([pasada 4.G](#gcp-pasada-4g)): carril B con Agent Retrieval (BM25, vector, híbrida con
  RRF y VertexRanker) y Ranking API; carril A con RAG Engine (un corpus por ACL) y Agent Search.

**Por defecto la API no hace llamadas cloud.** Los endpoints LLM devuelven 503 y sus
flujos se prueban con `FakeLLM`, un doble guionizado, no un modelo local. La nube solo
se activa componiéndola de forma explícita (ver "Composición cloud explícita").

## Conceptos y equivalencias

| Concepto | Local, carril B | Azure | AWS | GCP ([4.G](#gcp-pasada-4g)) | Carril C local |
|---|---|---|---|---|---|
| Léxico | BM25 con `rank-bm25` | Búsqueda textual de AI Search | Depende del backend de KB; S3 Vectors no ofrece BM25 | `TextSearch` de Agent Retrieval sobre `title` y `text` | BM25Retriever de LlamaIndex |
| Vector | Hashing de fase 3, **no semántico** | Embeddings de Foundry + AI Search | Titan + pgvector/S3 Vectors | Gemini (`RETRIEVAL_QUERY`) + Agent Retrieval | VectorIndexRetriever |
| Híbrida | Rankings fusionados por RRF | Híbrida con RRF | KB híbrida solo donde el backend la admite | `batch_search_data_objects` con `Ranker(rrf)` | QueryFusionRetriever |
| Filtros | Igualdad de metadatos + ACL del servidor | Filtros OData | Filtros de Retrieve/KB | Filtro JSON (`$in`, `$eq`, `$and`) en cada búsqueda | Prefiltrado antes de construir los retrievers |
| Reranking | Cobertura léxica, **no neuronal** | Semantic Ranker | Bedrock Rerank, incluido Cohere según región/modelo | Ranking API (`RerankerPort`) o VertexRanker integrado en el batch | Integración de reranker |
| Parent-child | Chunk -> documento padre | Campos de padre + recuperación adicional | Chunking jerárquico de KB | `get` por id + expansión de `RetrievalService` | AutoMergingRetriever/docstore |
| RAG gestionado, carril A | Sin equivalente local real | Foundry IQ (`retrieve`) + Foundry Agent Service vía MCP | Retrieve / RetrieveAndGenerate de KB | RAG Engine (4.G2) y Agent Search (4.G3) | No sustituye al carril A |

El mismo contrato permite comparar implementaciones, pero **ninguna equivalencia implica
idéntica calidad, seguridad o funcionalidades entre proveedores**. Los adaptadores
cloud se validan con dobles; en la nube solo se ha validado Azure (18-10-2026, ver
[resultados](#resultados-en-azure-18-10-2026)). AWS y GCP siguen sin validación real de región,
permisos o calidad.

### 4.3 · SDKs sin ejecutar la nube

> Redactado el 2026-10-08, antes de la validación en Azure: lo que esa validación resolvió va
> marcado como "resuelto el 18-10-2026".

Los clientes se inyectan, nunca se crean durante el arranque local. La API conserva
su composición local: este incremento no añade un interruptor que active coste.
Los tests de AI Search capturan peticiones; los de AWS usan clientes con credenciales
ficticias y `botocore.stub.Stubber`. Se verifica también el enum de Rerank contra el
modelo instalado de botocore, porque Stubber no valida todos los valores de enums.

**Azure, carril B.** `AzureSearchRetrieval` implementa `RetrievalPort`. La híbrida envía
texto y `VectorizedQuery` al mismo índice: AI Search fusiona rankings mediante RRF.
Con `semantic=True`, se envía `semantic_query` y `knowledge-semantic`; el score expuesto
es `@search.rerankerScore`, no el score RRF. No es un `RerankerPort` genérico al que
podamos pasar candidatos ajenos a ese índice. Las consultas vectoriales solicitan
50 vecinos para alimentar al ranker, con `vector_filter_mode=preFilter`; la ventana
semántica solicitada (`candidate_k`) no puede superar 50. La consulta textual sin
semántica no invoca embeddings. `get` recupera el ID codificado y comprueba ACL.
Un vector cloud exige el mismo encoder/configuración que la ingesta: 1024 dimensiones
por sí solas no prueban compatibilidad. Debe garantizarlo la composición de 4.4.

El esquema de ingesta nativa ahora incluye `title`, `acl` filtrable y configuración
semántica. **No se ha actualizado ningún índice cloud.** Antes de probarlo habrá que
actualizar el esquema y reingerir metadatos ACL explícitos, con confirmación (**resuelto el
18-10-2026**: corpus clasificado con ACL e índice `knowledge` reingerido, ver
[resultados](#resultados-en-azure-18-10-2026)). No se
asigna acceso público por defecto en estos adaptadores cloud; una ACL ausente se
deniega. La política didáctica del cargador local no se aplica automáticamente a
los pipelines cloud. El índice gestionado Azure de fase 3 tiene otro esquema y no se
puede enchufar directamente a este adaptador del índice nativo.

**AWS, reranking B.** `BedrockReranker` implementa `RerankerPort`: recibe candidatos
previamente autorizados por `RetrievalService`, envía solo su texto y aplica los índices
devueltos sobre los registros originales. Rechaza índices duplicados/fuera de rango
y scores no finitos. No modifica las fuentes ni acepta el texto retornado por el modelo.
El ARN debe elegirse por disponibilidad regional; el ARN de Cohere del test no demuestra
que haya acceso al modelo en la cuenta. El reranker no decide la ACL.

**AWS, KB A.** `BedrockKnowledgeBase` implementa `ManagedKnowledgePort`, distinto del RAG
extractivo. KB crea el embedding de la consulta y, con RetrieveAndGenerate, también
orquesta la generación internamente: no reutiliza nuestro gateway Python de `LLMPort`.
Es la diferencia deliberada entre carril A gestionado y B/C composables. Los filtros
de metadatos se combinan con ACL del servidor y las referencias se vuelven a comprobar.
Los sidecars de ingesta conservan `acl` y `event_id` explícitos; el corpus ya cargado
sin ACL requiere clasificación y resincronización antes de validarlo en cloud.

La KB de fase 3 usa S3 Vectors: este incremento usa `SEMANTIC` y rechaza `HYBRID`, salvo
que una composición declare un store compatible. No inventamos BM25 sobre S3 Vectors.
El adaptador solo acepta referencias textuales S3 con `document_id`; no soporta otros
conectores ni respuestas multimodales. Si Retrieve o Rerank devuelven `nextToken`, falla
explícitamente: la paginación completa es un seguimiento, no se entrega un ranking
truncado como si estuviera completo.

Las citas gestionadas tienen texto generado, span normalizado `[start, end)` y fuentes
con texto literal, URI y un ID estable derivado de KB/documento/URI/texto. Se aceptan
offsets finales inclusivos o exclusivos solo si coinciden con el texto declarado.
No se reutilizan sesiones entre peticiones, evitando mezclar scopes de usuarios.
Sin citas o tras intervención de guardrail, se abstiene. Spans falsos, fuentes sin ACL,
filtros incumplidos o texto no blanco fuera de los spans provocan rechazo completo.
Esta política de cobertura es conservadora: formatos o marcadores del proveedor
pueden provocar rechazo y deben medirse en 4.4 antes de relajarla. Una fuente citada
es un snapshot retornado por la KB, no una relectura independiente de S3 ni un `href`
de la API local. La validación estructural **no comprueba entailment ni fidelidad**.

**Azure, carril A: sustitución aprobada el 2026-10-08.** La [documentación oficial de On Your Data](https://learn.microsoft.com/en-us/azure/foundry-classic/openai/concepts/use-your-data)
consultada el 2026-10-08 anuncia su retirada el **14 de octubre de 2026**; solo admite
las versiones listadas de GPT-4o/GPT-4o-mini, no los GPT-4.1 mini/nano previstos aquí.
Por este motivo, Sergio confirma sustituir On Your Data por **Foundry Agent Service
con Foundry IQ**, la alternativa recomendada por Microsoft. La aprobación es de
arquitectura: no autoriza crear recursos ni invocar modelos con coste.

**Azure, carril A: implementación offline.** `FoundryIQKnowledge` implementa el mismo
`ManagedKnowledgePort` que Bedrock KB. Foundry IQ es una *knowledge base* de AI Search
que orquesta *knowledge sources*; aquí una knowledge source `searchIndex` reutiliza el
índice nativo del carril B (`knowledge-semantic`, campos `chunk_id/text/metadata_json`).
Verificado contra `azure-search-documents` 12.0 instalado: `KnowledgeBaseRetrievalClient`
envía `POST /knowledgebases('kb')/retrieve?api-version=2026-04-01` (GA).

- **`retrieve` (determinista):** intent semántico, ACL y filtros como `filterAddOn` del
  servidor, referencias con `sourceData`. Cada referencia se vuelve a validar: tipo
  `searchIndex`, `docKey` igual a la clave del `chunk_id`, ACL y filtros. Devuelve el
  `chunk_id` canónico, el mismo `source_id` que los carriles B/C. Una respuesta parcial
  (`206`, `activity[].error`) se rechaza en lugar de entregar resultados incompletos.
- **`answer` (Agent Service):** el agente invoca la herramienta MCP
  `knowledge_base_retrieve` y cita con `【mensaje:resultado†fuente】`. Se aceptan solo
  llamadas completadas a esa herramienta del `server_label` configurado; cada marca
  debe apuntar a un resultado real de esa llamada y no se admite texto sin cita.
  `I don't know` o una respuesta vacía es abstención. Responder sin consultar la KB
  se rechaza. Las marcas se eliminan y los spans se calculan sobre el texto limpio.

**Límite de seguridad importante.** La app no puede añadir filtros a la llamada MCP
que decide el agente, y la salida MCP solo trae los campos de la configuración semántica
(título y texto): ni `chunk_id`, ni `document_id`, ni ACL. Por eso:

- El aislamiento se garantiza en el servidor: **una knowledge source por audiencia** con
  `baseFilter` (p. ej. `acl eq 'public'`), una knowledge base y un agente vinculados a
  ella. `baseFilter` solo existe en la API preview `2026-08-01-preview`; las
  definiciones REST están en `knowledge_source_definition`/`agent_definition`.
- El adaptador exige que el scope pedido coincida con la audiencia del agente y rechaza
  filtros por petición, en lugar de ignorarlos en silencio.
- ~~La referencia de una respuesta del agente tiene `source_id` hash por contenido y
  `document_id` vacío: **no es comparable 1:1 con B/C** y no se recomprueba la ACL por
  referencia.~~ **Resuelto el 18-10-2026:** en la nube, cada cita trae una anotación
  `url_citation` con la clave del chunk, así que las referencias llevan `chunk_id` y
  `document_id` reales, son comparables 1:1 con B/C y se recomprueba la ACL de cada documento
  citado (ver [hallazgos](#resultados-en-azure-18-10-2026)).

La knowledge base se define **sin modelos** y el endpoint MCP usa la API GA: retrieval
minimal y extractivo, sin planificación ni síntesis con LLM dentro de AI Search; el
único LLM es el modelo del agente (`gpt-4.1-mini`). Activar *query planning* o *answer
synthesis* (preview) añade coste y otro punto de generación a evaluar. Si más adelante
se usan ACL de Entra (`x-ms-query-source-authorization`), recordar que, sin token,
las fuentes con permisos devuelven resultados **sin filtrar**.

No se ha instalado `azure-ai-projects`: el agente se consume con la API Responses de
`openai` (ya instalado), apuntando a `{project_endpoint}/openai/v1` con un token de Entra
(`https://ai.azure.com/.default`). Referencias: [Foundry IQ](https://learn.microsoft.com/en-us/azure/foundry/agents/concepts/what-is-foundry-iq),
[conectar un agente](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/foundry-iq-connect)
y [retrieve/MCP](https://learn.microsoft.com/en-us/azure/search/agentic-retrieval-how-to-retrieve).

Referencias técnicas: [Semantic Ranker](https://learn.microsoft.com/en-us/azure/search/semantic-how-to-query-request),
[Bedrock Rerank](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_agent-runtime_Rerank.html)
y [RetrieveAndGenerate](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_agent-runtime_RetrieveAndGenerate.html).

### Por qué RRF

BM25 y cosine similarity no comparten escala. No sumamos sus scores directamente:

```mermaid
flowchart LR
  Q["Pregunta + scope"] --> F["Filtro ACL del servidor"]
  F --> L["Ranking léxico"]
  F --> V["Ranking vectorial"]
  L -->|"posiciones"| R["Fusión RRF"]
  V -->|"posiciones"| R
  R -->|"candidate_k"| K["Reranker opcional"]
  K -->|"top_k"| X["Recomprobar ACL y filtros"]
  X --> S["Fuentes y citas"]
```

$$
\operatorname{RRF}(d) = \sum_{r \in rankings} \frac{1}{60 + position_r(d)}
$$

Solo contribuyen los rankings en los que aparece el documento; las posiciones empiezan
en 1. Se fusionan IDs de chunk, no títulos, y el desempate es determinista por ID.
Esta fórmula corresponde al carril nativo; el carril C delega en la implementación
RRF del framework. No exigimos igualdad de scores entre carriles. Los duplicados dentro
de un ranking no cuentan dos veces. `candidate_k` controla el
recall previo a la fusión/reranking; `top_k` controla el contexto final.

### Estrategias avanzadas

- **Rewrite:** el LLM devuelve una consulta más precisa; después se busca con híbrida.
- **HyDE:** genera un pasaje hipotético, lo embebe y busca por vector. El pasaje nunca
  se incorpora como fuente ni como respuesta.
- **Subpreguntas:** hasta cuatro consultas; sus resultados se deduplican y fusionan por RRF.
- **Router:** selecciona un índice lógico mediante `doc_type`. En este incremento son
  particiones del mismo corpus, no índices físicos independientes.
- **Auto-retrieval:** infiere filtros de una lista cerrada. No acepta ACL y no puede
  reemplazar filtros explícitos del usuario. Un conflicto se rechaza.
- **Parent-child:** recupera pequeños chunks y amplía al documento padre autorizado.
  Es expansión explícita, disponible en ambos motores.
- **Auto-merge:** en LlamaIndex, sustituye los hijos recuperados por el padre si su
  proporción supera `merge_ratio` (por defecto 0.5). Un hijo de tres no amplía; dos de
  tres sí. Los hits vectoriales con score cero se descartan antes de calcular el ratio.
  Puede reducir el número final de hits: no se rellena con fuentes irrelevantes.

El plan del LLM se valida con los structured outputs de fase 2. Puede proponer búsquedas,
pero no decide acceso, reembolsos ni otras reglas de negocio.

## Ejecutar en local

Desde la raíz del monorepo:

```powershell
uv sync --all-packages --locked
uv run uvicorn retrieval.app:create_app --factory --host 127.0.0.1 --port 8010
```

Swagger: http://127.0.0.1:8010/docs. Diagnóstico: http://127.0.0.1:8010/health.

Para ejecutar el carril C en otro puerto:

```powershell
$env:RETRIEVAL__ENGINE = "llamaindex"
uv run uvicorn retrieval.app:create_app --factory --host 127.0.0.1 --port 8012
```

`RETRIEVAL__ENGINE=native|llamaindex` selecciona el motor. `/health` identifica el motor
activo; no depende del motor de ingesta de fase 3. Cambiar esta variable requiere
reiniciar el proceso. No se modifica `Settings.llm` global de LlamaIndex: la fusión usa
una sola consulta y un guard que falla si intenta invocar un modelo; los embeddings
siempre se pasan mediante `PortEmbedding`.

Por defecto lee **los primeros 500 documentos** del JSONL existente, con chunks de
80 palabras y solape de 15, igual que la ingesta nativa por defecto. `/health` devuelve
el número efectivo de documentos/chunks y los baselines utilizados. Esta muestra
depende del orden del corpus; no es representativa para medir calidad.

```powershell
$body = @{
    query = "reembolso gastos de gestion"
    filters = @{ language = "es"; category = "candlelit" }
    top_k = 3
    candidate_k = 20
} | ConvertTo-Json -Depth 4
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8010/search/hybrid -ContentType "application/json" -Body $body
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8010/rag/extractive -ContentType "application/json" -Body $body
```

| Ruta POST | Comportamiento local |
|---|---|
| `/search/bm25` | Ranking léxico |
| `/search/vector` | Ranking por cosine de hashing |
| `/search/hybrid` | BM25 + vector + RRF |
| `/search/rerank` | Híbrida + cobertura léxica |
| `/search/parent-child` | Híbrida + expansión de padres |
| `/search/auto-merge` | Carril C: vector + AutoMergingRetriever; nativo: 503 explícito |
| `/search/rewrite` | 503 sin LLM configurado |
| `/search/hyde` | 503 sin LLM configurado |
| `/search/subquestions` | 503 sin LLM configurado |
| `/search/router` | 503 sin LLM configurado |
| `/search/auto` | 503 sin LLM configurado |
| `/rag/extractive` | Texto literal con citas; admite `strategy` |
| `/rag/llm-extractive` | 503 sin LLM, salvo abstención sin candidatos |

Cada cita incluye `source_id`, `document_id`, `title`, `quote` y `href`. Un GET a
`href` devuelve el texto del que procede. Una fuente inexistente o no autorizada
devuelve el mismo 404. No hay acceso al sistema de ficheros desde esta ruta.

### Reutilizar PostgreSQL de fase 3

Con PostgreSQL arrancado y migrado, y el índice nativo `knowledge` ya cargado con hashing:

```powershell
$env:RETRIEVAL__SOURCE = "postgres"
$env:RETRIEVAL__INDEX_NAME = "knowledge"
$env:RETRIEVAL__MAX_DOCUMENTS = "500"
uv run uvicorn retrieval.app:create_app --factory --host 127.0.0.1 --port 8011
```

Esto toma una **instantánea en memoria al arrancar**, solo con SELECT. El límite se
aplica a documentos completos, no a chunks aislados. Cambios posteriores de la ingesta
requieren reiniciar el servicio. BM25 y vectores se consultan en memoria, **no con HNSW
en PostgreSQL**. Los padres SQL se reconstruyen concatenando los chunks, conservando
sus solapes; no son una copia byte a byte del Markdown original.

Se verifica que los embeddings coincidan con hashing del título + texto de fase 3.
Un índice Titan/OpenAI de 1024 dimensiones no es compatible con consultas de hashing:
el arranque lo rechaza. Ambos motores leen la misma tabla nativa `knowledge_chunks`.
Las tablas propias de ingesta de LlamaIndex no se leen en este incremento: el carril C
reconstruye nodos y un docstore en memoria a partir de la instantánea común.

La lectura real se verificó el 2026-10-08 con 134 documentos y 134 chunks existentes;
ambos motores respondieron a `refund` filtrando idioma y categoría, con fuente
`policy-candlelit-en`. PostgreSQL se arrancó conservando su volumen, sin migraciones,
cargas ni borrados. Hay un test marcado `integration` de solo lectura: funciona también
contra un esquema migrado sin datos; en ese caso valida el camino SQL vacío, no calidad.

```powershell
uv run pytest services/retrieval/tests/test_retrieval_api.py -m integration
```

### Comparación reproducible de carriles B/C

```powershell
uv run python -m retrieval.compare "reembolso gastos de gestion" --filter language=es --filter category=candlelit --top-k 3
uv run python -m retrieval.compare "refund" --source postgres --filter language=en --filter category=candlelit
```

El comando no genera datos, escribe ficheros ni invoca modelos. Carga una sola instantánea
y la comparte entre motores, con el mismo límite y chunking; no hace dos lecturas SQL
entre las que una ingesta concurrente pudiera cambiar los datos. Informa de IDs
resolubles y tiempo de consulta.
La versión local del carril C construye los retrievers/índices autorizados en cada
consulta, fuera del event loop con `asyncio.to_thread`; ese coste está incluido en sus
tiempos. No es un benchmark de servicios persistentes ni de calidad semántica.

BM25 nativo usa BM25Plus (`rank-bm25`); LlamaIndex usa BM25S y su política predeterminada
de stopwords inglesas, sin stemming. Normalizamos mayúsculas y acentos antes de BM25
en ambos carriles, pero los scores y el desempate pueden diferir por las implementaciones.
El vector reutiliza exactamente los embeddings de cada chunk, sin reembeber metadatos.

En el corpus actual hay un chunk por documento: ambas estrategias de padres devuelven
el mismo padre. Los tests con tres hijos distinguen expansión explícita y auto-merging.
La jerarquía reconstituida tiene un nivel padre/hijos, no los tres niveles del parser
jerárquico de ingesta de fase 3; integrar su docstore persistente sigue siendo un extra.

## Composición cloud explícita

`retrieval/cloud.py` es la raíz de composición cloud. Nada se crea por defecto; cada
opción distinta del valor por defecto **tiene coste** al consultar. Construir los
clientes no llama a la red; si falta configuración, el arranque falla en vez de degradar
en silencio a local, y lo ya construido se cierra. Los clientes se cierran al apagar.

| Variable | Valores | Efecto |
|---|---|---|
| `RETRIEVAL__BACKEND` | `local` \| `pgvector` \| `azure_search` \| `gcp_vector_search` | Corpus en memoria o carril B en PostgreSQL en vivo (`POSTGRES__*`, 4.P1; sin coste con hashing en Docker), AI Search (`AZURE_SEARCH__*`) o Agent Retrieval (`GCP__*`, `GCP_VECTOR_SEARCH__*`) |
| `RETRIEVAL__EMBEDDINGS` | `hashing` \| `azure` \| `bedrock` \| `gcp` | Encoder de consulta; debe ser el de la ingesta. `local` exige `hashing` |
| `RETRIEVAL__SEMANTIC_RANKER` | `false` \| `true` | Ranker integrado en el backend: Semantic Ranker (AI Search) o VertexRanker (Agent Retrieval) |
| `RETRIEVAL__RERANKER` | `token-coverage` \| `bedrock` \| `gcp` | `/search/rerank` con Bedrock Rerank (`BEDROCK__RERANK_MODEL_ARN`) o la Ranking API (`GCP_RANKING__*`) |
| `RETRIEVAL__LLM` | `none` \| `gateway` | Gateway de fase 2: rewrite, HyDE, subpreguntas, router, auto y `llm-extractive` |
| `RETRIEVAL__MANAGED` | `none` \| `bedrock_kb` \| `foundry_iq` \| `rag_engine` \| `agent_search` | Carril A en `POST /managed/retrieve` y `POST /managed/answer` |

Las combinaciones incoherentes fallan al validar la configuración: un backend cloud con
hashing (no hay un encoder compatible) o un ranker integrado sin backend cloud. Con `backend=local`, un
reranker o un LLM cloud se combinan con el corpus local. `/health` informa de cada pieza
activa y `cloud_calls`. Las rutas `/managed/*` usan siempre el scope público y devuelven
503 si no hay carril gestionado; en Foundry IQ, `answer` exige además
`FOUNDRY_IQ__PROJECT_ENDPOINT`.

**Aprovisionamiento de Foundry IQ.** `scripts/provision_foundry_iq.py` imprime en dry-run
la knowledge source (con `baseFilter` de la audiencia), la knowledge base sin modelos, la
conexión `RemoteTool` y el agente. Con `--apply` (nube, con confirmación) crea la knowledge
source por la API preview y **relee el `baseFilter` y falla si no se conservó**: enviarla
por la API GA lo descartaría y el agente vería todo el índice. Después crea la knowledge
base (GA), la conexión por ARM y el agente.

**Terraform.** `foundry_project_principal_id` (opcional) asigna *Search Index Data
Reader* a la identidad del proyecto de Foundry, que usa el agente para invocar el MCP de
la knowledge base. Con `search_sku = "basic"` se activa el plan gratuito del Semantic
Ranker (1000 consultas/mes), necesario para el ranker del carril B y para Foundry IQ. El
proyecto de Foundry y el despliegue del modelo se crean en el portal, como en fase 2.
Validado sin coste con `fmt -check`, `init -backend=false` y `validate`.

## Seguridad y límites de la respuesta

El cargador asigna acceso `public` a `policy`, `faq`, `venue_guide` y `event_sheet`, e
`internal` a `handbook` y tipos desconocidos. Una ACL explícita se conserva. Esta es
una **política didáctica de clasificación**: en producción, el propietario del dato
debe clasificarlo y revisar si una ficha de evento contiene información interna.

El puerto deniega metadatos sin ACL. La API local siempre usa el scope público; no
confía en cabeceras ni en el cuerpo para ampliar permisos. El servicio vuelve a
comprobar acceso y filtros antes de entregar candidatos y padres. No se ha implementado
autenticación Entra/Cognito ni acceso interno por HTTP.

La respuesta local copia evidencia literal, con un máximo de 4000 caracteres por
fuente. Sin candidatos se abstiene. Con LLM, solo se permiten selecciones de citas
literales de los candidatos autorizados; no IDs externos ni texto inventado. Un fallo
de cita devuelve 502, nunca una respuesta parcialmente válida.

**Una cita literal prueba procedencia, no relevancia, vigencia ni verdad del contenido.**
La selección puede ser equivocada; hashing puede tener colisiones. No afirmamos que el
sistema recupere siempre el fragmento correcto. Tampoco generamos todavía una síntesis
libre: para permitirla hacen falta comprobaciones de fidelidad y evals.

Este backend es para aprender y validar contratos, no para 300 M de usuarios: carga
una muestra en RAM, recalcula BM25 sobre candidatos autorizados y hace búsqueda vectorial
exacta. En carril C, la construcción y retrieval se ejecutan fuera del event loop; en
carril B el trabajo CPU sigue siendo directo. Persistencia lexical, cachés, límites de contexto
por tokens, autenticación y escala se deben resolver antes de producción.

## Verificación y siguientes incrementos

```powershell
uv run pytest packages/genaipocs_core/tests/test_retrieval.py services/retrieval/tests/test_retrieval_api.py
uv run pytest packages/genaipocs_core/tests/test_cloud_retrieval.py packages/genaipocs_core/tests/test_cloud_vector_stores.py packages/genaipocs_core/tests/test_managed_ingestion.py
uv run pytest packages/genaipocs_core/tests/test_foundry_iq.py services/retrieval/tests/test_retrieval_cloud.py
uv run python scripts/provision_foundry_iq.py
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

Cobertura local: RRF por rango y deduplicación; filtros previos a top-k; ACL y fuentes
privadas; estrategias con `FakeLLM`; parent-child; citas literales, citas inventadas y
abstención; contrato HTTP y límites del cargador sin modificar el corpus. Los mismos
tests se ejecutan con ambos motores. Se verifican también el umbral de auto-merging,
los padres privados, hits con score cero y el bloqueo de los modelos por defecto.

### Informe de estado al 2026-10-08

> Histórico. **Actualizado el 18-10-2026:** en Azure ya están hechos los pendientes 1–3 (corpus
> con ACL, Foundry IQ aprovisionado, comparativa A/B/C y estrategias con LLM ejecutadas con
> modelos reales); ver [resultados en Azure](#resultados-en-azure-18-10-2026). Siguen pendientes
> AWS y la [pasada GCP](#gcp-pasada-4g).

| Bloque | Estado | Lo que falta |
|---|---|---|
| 4.1, carril B local + FastAPI | Publicado (`78b004a`) | Nada local |
| 4.2, carril C LlamaIndex + SQL | Publicado (`e426802`) | Extra: docstore jerárquico persistente de fase 3 |
| 4.3, SDK AI Search y Bedrock | Publicado (`c1cb588`) | Validación real |
| Carril A Azure (Foundry IQ + Agent Service) | Publicado (`a9b9fc1`) | Crear KS/KB/agente y validación real |
| Composición cloud, rutas `/managed/*`, aprovisionamiento e IaC | Implementado y probado en local | Validación real |
| Comparativa cloud A/B/C | Azure hecha (18-10-2026, ver resultados abajo) | AWS: ver [pendientes con coste](pendientes-cloud.md) |
| Pasada GCP (4.G1–4.G3, añadida el 20-11-2026) | Publicada (`0b3e2c3`, `248d2ba`, `9beaf31`; cierre `2209ca2`) | Validación real ([pendientes](pendientes-cloud.md#fase-4-gcp)) |

Las estrategias rewrite, HyDE, subpreguntas, router y auto-retrieval están implementadas,
probadas con dobles de `LLMPort` y conectadas al gateway con `RETRIEVAL__LLM=gateway`;
**no se han ejecutado con modelos reales**. La generación gestionada de AWS y de Azure
está expuesta en `/managed/answer`. No hay comparativa cloud ejecutada.

Pendientes en la nube (aplazados, como en las fases 2 y 3; todos con coste y confirmación):

1. Clasificar el corpus con `acl` explícita y reingerir en AI Search y Bedrock KB.
2. AI Search `basic`, proyecto de Foundry, rol de su identidad y
  `provision_foundry_iq.py --apply`; habilitar Cohere Rerank y el modelo de generación
  de Bedrock KB.
3. Comparar A/B/C con el mismo corpus y preguntas: coste, latencia, citas y abstención,
  sin asumir soporte HYBRID en S3 Vectors. Documentar los resultados aquí.

Las evals sistemáticas con golden dataset, hit rate/MRR y gates de calidad son la fase 5;
los tests actuales validan contratos, no la calidad del retrieval.

## Resultados en Azure (18-10-2026)

Corpus de evals clasificado con ACL explícita (114 chunks `public` y 17 `internal` en el índice
`knowledge` del carril B), embeddings `text-embedding-3-small` (1024), AI Search Basic en
`francecentral` con Semantic Ranker (plan gratuito) y Foundry IQ + Agent Service en el proyecto
`genaipocs`. Golden dataset completo: 144 preguntas (114 con respuesta, 30 sin ella o internas).

**Carriles B y C frente a la nube** (`python -m rag_evals.retrieval_eval --engine azure
--engine azure-semantic`, informe en `evals/reports/azure/`):

| Carril / estrategia | hit@1 | MRR | nDCG@5 | recall@5 | Fugas ACL | Latencia p50 / p95 |
|---|---|---|---|---|---|---|
| Local nativo · vector (`hashing`) | 0,947 | 0,974 | 0,897 | 0,759 | 0 | 0 ms / 0 ms |
| Local nativo · híbrida (`hashing`) | 0,912 | 0,953 | 0,875 | 0,741 | 0 | 2 ms / 2 ms |
| Azure · BM25 | 0,983 | 0,990 | 0,904 | 0,746 | 0 | 54 ms / 92 ms |
| Azure · vector | **1,000** | **1,000** | 0,979 | 0,952 | 0 | 173 ms / 257 ms |
| Azure · híbrida (RRF) | **1,000** | **1,000** | 0,922 | 0,789 | 0 | 191 ms / 262 ms |
| Azure · híbrida + Semantic Ranker | 0,991 | 0,993 | **0,980** | **0,974** | 0 | 228 ms / 418 ms |

- Los embeddings reales suben el recall@5 del vector de 0,76 a 0,95: las cifras locales con
  `hashing` validaban el arnés, no la calidad semántica (como avisaba la fase 5).
- **La híbrida RRF rinde peor que el vector solo** con embeddings buenos: la parte BM25 diluye
  el orden (nDCG 0,922 frente a 0,979). El Semantic Ranker lo recupera y da el mejor recall
  (0,974) a cambio de ~40 ms de p50. Conclusión para Genaipocs: vector, o híbrida **con** ranker;
  no híbrida a secas.
- 0 fugas de ACL en todas las estrategias: la ACL viaja como filtro del servidor y se vuelve a
  comprobar en la aplicación.

**Carril A · Foundry IQ** (`retrieve` en las 144 preguntas; `answer` con el agente en una
muestra de 15 sin filtros: 10 con respuesta y 5 sin ella):

| Medida | Resultado |
|---|---|
| `retrieve` (determinista) | hit@5 **1,000** · MRR 0,993 · 0 documentos prohibidos · p50 100 ms / p95 151 ms |
| `answer` · con respuesta | **10/10** respondidas con cita al documento correcto; el literal esperado aparece en 8/10 (las otras 2 parafrasean) |
| `answer` · sin respuesta | **4/5** abstenciones correctas; 1 sobre-respuesta (ver hallazgos) |
| `answer` · latencia | p50 2,6 s / p95 4,3 s (agente + MCP + `gpt-4.1-mini`) |
| Coste | ~0,02 $ los 15 `answer`; `retrieve` sin LLM (Semantic Ranker en plan gratuito) |

Las referencias del agente ya traen `chunk_id` y `document_id` reales: el carril A **sí es
comparable 1:1** con B y C, y la ACL de cada documento citado se vuelve a comprobar.

### Hallazgos en la nube

| Hallazgo | Causa | Solución |
|---|---|---|
| El agente no podía enumerar herramientas (400) | El endpoint MCP de la knowledge base **solo existe en versiones preview**; con la GA (`2026-04-01`, válida para gestionar y para `retrieve`) responde "api-versión does not exist" | `MCP_API_VERSION = PREVIEW_API_VERSION` y test de regresión |
| La herramienta fallaba con "A Knowledge Base model must be specified" | En preview, el esfuerzo de razonamiento por defecto exige un modelo en la KB; la nuestra no tiene (retrieval extractivo, sin LLM) | KB creada en preview con `retrievalReasoningEffort: minimal` y `outputMode: extractiveData`, verificados tras el `PUT` |
| El formato real del agente no era el supuesto | Agent Service devuelve `{"documents": [{"id", "content"}]}` con los `sourceDataFields` en `content`; las marcas `【4:0†source】` no se pueden mapear por `message_idx`, pero cada una trae una anotación `url_citation` con la clave del chunk | El parser mapea cada cita por su anotación a un documento devuelto por la KB, comprueba su ACL (sin ACL se deniega) y falla cerrado ante cualquier otra cosa |
| Abstenciones rechazadas | `"I don't know."` con punto; en español, el modelo no repetía la frase pactada | Abstención tolerante a la puntuación; si la KB no devolvió nada y no hay citas, se descarta el texto del modelo y cuenta como abstención |
| Hasta 34 documentos por llamada y citas de relleno | La KB no tenía límite de salida | `retrieveDefaults.maxOutputDocuments = 5`, coherente con el `top_k` de B y C |
| `POST /agents` falla con 409 al reaprovisionar | Foundry versiona los agentes | `publish_agent`: crea o publica una versión nueva (también en `provision_foundry_agent.py`) |
| Sobre-respuesta en una pregunta interna (`acl-schedule-change-en`) | El agente respondió con políticas públicas cercanas (cambios de fecha) en lugar de abstenerse; cita bien, pero no responde a lo preguntado | Ningún validador estructural lo detecta: necesita un juez de fidelidad (pendiente de la fase 5) |

### Estrategias con LLM sobre AI Search (18-10-2026)

`python -m rag_evals.retrieval_eval --engine azure --engine azure-semantic --budget-usd 0.50`
(informe en `evals/reports/azure/retrieval-llm.md`). El planificador va por el gateway (router →
`gpt-4.1-nano`): 1.444 llamadas, **0,10 $** y ~23 min con 144 preguntas × 5 estrategias × 2
motores. Sobre la híbrida + Semantic Ranker (la mejor sin LLM):

| Estrategia | hit@1 | nDCG@5 | recall@5 | Planes fallidos | p50 |
|---|---:|---:|---:|---:|---:|
| Híbrida + Semantic Ranker (sin LLM) | 0,991 | **0,980** | **0,974** | — | **223 ms** |
| rewrite | 0,991 | 0,981 | 0,969 | 2 | 897 ms |
| HyDE | 0,982 | 0,975 | 0,974 | 2 | 729 ms |
| subpreguntas | 0,912 | 0,902 | 0,925 | 2 | 1.192 ms |
| router (`doc_type`) | 0,947 | 0,938 | 0,934 | 4 | 734 ms |
| auto (filtros inferidos) | 0,781 | 0,757 | 0,750 | 2 | 828 ms |

- **Ninguna estrategia con LLM mejora a la búsqueda sin LLM**, y todas multiplican la latencia
  por 3–5. Con preguntas bien formadas (las del golden dataset lo son) no hay nada que reescribir.
  Pueden compensar con preguntas reales ambiguas o largas; habría que medirlo con tráfico real
  antes de pagarlas. Decisión para Genaipocs: sin planificación con LLM por defecto.
- **auto es peligrosa**: inferir filtros convierte un error del modelo en 0 resultados (un filtro
  equivocado excluye la respuesta correcta). Pierde sobre todo en fichas de evento (ciudad o
  evento escritos de otra forma).
- Los "planes fallidos" son las preguntas de inyección de prompt: **Prompt Shields** bloquea al
  planificador y la pregunta se queda sin resultados (lo seguro).

Hallazgos (con su test de regresión):

| Hallazgo | Arreglo |
|---|---|
| Con un esquema de "lista de 1 a 4 consultas", `nano` devolvía varias en rewrite, HyDE, router y auto (10–35 % de las preguntas), y el código las rechazaba: la primera medición daba hit@5 de 0,61 en router | Esquema propio de una sola consulta (`SingleQueryPlan`) para esas estrategias: el modo *strict* hace imposible devolver varias. **El esquema es el guardarraíl**, no la validación posterior |
| auto copiaba la etiqueta visible («Gastronomía y bebidas») en vez del código (`food_drink`) y filtraba por un valor inexistente | `category` y `doc_type` como enumeraciones del dominio en el esquema; el idioma de la pregunta deja de ser un filtro. auto sube de 0,69 a 0,83 de hit@5 |

Pendiente: AWS (Bedrock KB y Bedrock Rerank).

<a id="gcp-pasada-4g"></a>

## GCP (pasada 4.G)

**Objetivo:** consultar en GCP lo que la [3.G](fase-3-comparativa.md#7-gcp-pasada-3g) indexó, con
las mismas garantías que en Azure y AWS: ACL en el servidor y comprobada otra vez en la app, nada
que degrade en silencio y citas verificables. Coste 0: todo con dobles construidos desde la
documentación y los tipos reales de los SDK.

| Subfase | Commit | Qué |
|---|---|---|
| 4.G1 | `0b3e2c3` | Carril B: `AgentRetrievalSearch` (BM25, vector, híbrida con RRF y VertexRanker opcional), `VertexRankingReranker` (Ranking API), composición y `retrieval_eval --engine gcp` |
| 4.G2 | `248d2ba` | Carril A: RAG Engine (`retrieve_contexts` por corpus de ACL y respuesta de Gemini con *grounding*) |
| 4.G3 | `9beaf31` | Carril A: Agent Search (antes Vertex AI Search) con ingesta, Terraform y `answer_query` con citas |
| Cierre | `2209ca2` | Estado en `AGENTS.md` y `README.md`, decisiones de la pasada y lecciones aprendidas |

Resultados: solo locales (dobles construidos desde la documentación y los tipos reales de los
SDK; suite completa en verde). Las medidas reales están en
[pendientes](pendientes-cloud.md#fase-4-gcp) y se anotarán aquí, como los
[resultados en Azure](#resultados-en-azure-18-10-2026).

### Verificación previa (20-11-2026)

| Comprobado | Resultado | Consecuencia |
|---|---|---|
| `google-cloud-vectorsearch` 0.11.6 | `batch_search_data_objects` con `TextSearch`, `VectorSearch` y `Ranker(rrf)`; el texto completo no exige índice ([búsqueda](https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/vector-search-2/query-search/search)) | Híbrida en el servidor, como en AI Search; `vector_search.tf` no cambia |
| VertexRanker integrado | `semantic-ranker-fast@latest` es el único modelo y, **si el ranking falla, el batch devuelve el RRF sin avisar** ([reranking](https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/vector-search-2/query-search/reranking)) | El reranker de GCP por defecto es la Ranking API (falla de forma explícita); el integrado, solo como motor `gcp-semantic` de la comparativa (decidido con Sergio) |
| Ranking API | `discoveryengine_v1.RankServiceAsyncClient.rank`, modelos `semantic-ranker-default-004` y `fast-004` (1024 tokens por registro), hasta 200 registros; ~1 $ por 1000 consultas según fuentes de terceros ([ranking](https://docs.cloud.google.com/generative-ai-app-builder/docs/ranking)) | `VertexRankingReranker` con el modelo fijado (no `@latest`) |
| IAM | `roles/vectorsearch.dataObjectWriter` (ya asignado en la 3.G2) incluye `dataObjects.search` y `get`; la Ranking API pide `discoveryengine.rankingConfigs.rank`, incluido en `roles/discoveryengine.viewer` ([roles](https://docs.cloud.google.com/iam/docs/roles-permissions/vectorsearch)) | Un rol nuevo en `identity.tf`; la API `discoveryengine` ya estaba habilitada |
| Vertex AI Search | Desde el 22-04-2026 se llama **Agent Search**; la API sigue siendo Discovery Engine ([nombres](https://docs.cloud.google.com/gemini-enterprise-agent-platform/vertex-ai-name-changes)) | `RETRIEVAL__MANAGED=agent_search` en la 4.G3 |
| `search_data_objects` | Devuelve un *pager* asíncrono: iterarlo pide más páginas | Se usa solo la primera página, ya acotada por `top_k` |
| RAG Engine, `retrieveContexts` (4.G2) | **Un corpus por petición**, también al generar ([API](https://cloud.google.com/vertex-ai/generative-ai/docs/reference/rest/v1/projects.locations/retrieveContexts)); varios solo con *Cross Corpus Retrieval* (`AsyncRetrieveContexts`/`AskContexts`, v1beta1) | Una petición por corpus del scope y fusión por posición; la generación exige un scope de un solo corpus |
| Score de `RagManagedDb` | Es la **distancia** coseno (menor = mejor) ([salida de RAG Engine](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/model-reference/rag-output-explained)) | No se mezclan scores de corpus distintos: RRF sobre las posiciones |
| Agent Search, troceo (4.G3) | El *layout parser* (necesario para trocear) admite HTML, PDF y Office, **no TXT ni Markdown**; `chunk_size` de 100 a 500 y no se cambia tras crear el data store ([parsear y trocear](https://docs.cloud.google.com/generative-ai-app-builder/docs/parse-chunk-documents)) | La ingesta sube HTML generado desde el Markdown del corpus; 300 tokens, como RAG Engine y Bedrock |
| Agent Search, resultados | En modo `CHUNKS` la documentación solo muestra `uri` y `title`, pero `Chunk.DocumentMetadata` del SDK 0.20 trae `struct_data`; `answer_query` cita en **bytes UTF-8** (`Answer.Citation`) | La ACL se comprueba siempre por la ruta y, si llega, por `structData`; los filtros sin `structData` no se pueden comprobar: error |
| Agent Search, IAM y coste | `roles/discoveryengine.viewer` incluye `servingConfigs.search` y `.answer`; importar exige `documents.import` (`roles/discoveryengine.editor`) ([roles](https://docs.cloud.google.com/iam/docs/roles-permissions/discoveryengine)). Enterprise ~4 $/1000 consultas, índice gratis hasta 10 GiB, sin coste por hora ([precios](https://cloud.google.com/generative-ai-app-builder/pricing)) | `editor` solo mientras existe el data store; efímero igualmente (`agent_search_enabled`) |
| *Grounding* de Gemini | `grounding_supports[].segment` con índices en **bytes UTF-8** (inicio ausente = 0) y `grounding_chunk_indices` → `retrieved_context` (`uri`, `title`, `text`); solo chunks con confianza ≥ 0,6 | Conversión de bytes a caracteres; un segmento que corta un carácter es un error |

### 4.G1 · Carril B: Agent Retrieval y Ranking API

```powershell
uv run pytest packages/genaipocs_core/tests/test_gcp_retrieval.py services/retrieval/tests/test_retrieval_cloud.py
# Con coste (pendientes-cloud.md): colección de la 3.G2 llena, y en .env o en el shell
#   RETRIEVAL__BACKEND=gcp_vector_search, RETRIEVAL__EMBEDDINGS=gcp, RETRIEVAL__RERANKER=gcp
uv run python -m rag_evals.retrieval_eval --engine gcp --engine gcp-semantic   # → evals/reports/gcp/
```

[`adapters/gcp_retrieval.py`](../packages/genaipocs_core/src/genaipocs_core/adapters/gcp_retrieval.py):

| Modo | Petición | Score |
|---|---|---|
| `vector` | `search_data_objects` con `VectorSearch` (coseno) | `1 - distancia`, como el almacén de la 3.G2 |
| `bm25` | Batch con un `TextSearch` (`title`, `text`) y `Ranker(rrf)` | El del ranker (RRF), que el batch devuelve en `distance` |
| `hybrid` | Batch con `VectorSearch` + `TextSearch` y RRF con pesos 1:1 | Ídem |
| Cualquiera con `RETRIEVAL__SEMANTIC_RANKER=true` | Batch con ventana de 50 candidatos y `VertexRanker` sobre `{title}`/`{text}` | El del VertexRanker (o el RRF si falló: ver arriba) |
| `rerank` (estrategia) | Candidatos de cualquier modo → Ranking API | Score de la Ranking API sobre los registros originales |

Decisiones:

- **La ACL va con `$in` dentro de un `$and`**: el filtro admite como mucho dos niveles de
  anidación y un `$or` de ACL dentro del `$and` ya los gastaría. Los filtros de la petición solo
  pueden ser los del dominio (`FILTER_KEYS`): pedir `acl` es un error, la ACL es del servidor.
- **Todo modo con fusión pasa por el batch**, incluso BM25 solo: así su score siempre es el
  documentado del ranker. El de una búsqueda de texto suelta no está documentado.
- **Un resultado fuera del alcance o de los filtros es un error**, no algo que se descarta: indica
  que el filtro del servidor no se aplicó. Un score ausente (el campo es opcional en el proto) no
  se convierte en 0, y uno no finito se rechaza, como en AI Search.
- **La Ranking API ve posiciones, no identificadores**: cada registro lleva como id su índice en la
  lista, se pide sin detalles (`ignore_record_details_in_response`) y el orden se aplica sobre
  los registros originales. Ids desconocidos, repetidos o scores no finitos son un error.
- `get` (citas y parent-child) resuelve el id con el mismo hash que la ingesta (`object_id`) y
  comprueba que el objeto devuelto es el pedido y que su ACL lo permite.

**Composición** (`retrieval/cloud.py`): `RETRIEVAL__BACKEND=gcp_vector_search` exige
`RETRIEVAL__EMBEDDINGS=gcp` u otro encoder cloud (con `hashing` falla al validar) y
`GCP__PROJECT`; `RETRIEVAL__RERANKER=gcp` también funciona sobre el corpus local, como Bedrock
Rerank. Los clientes gRPC resuelven las credenciales (ADC) **al construirse**: sin ellas, el
servicio no arranca (`DefaultCredentialsError`), en lugar de degradar a local. Comprobado el
20-11-2026 sin ADC; los tests sustituyen las credenciales por anónimas.

**Evals** (`rag_evals.retrieval_eval`): motores `gcp` (BM25, vector, híbrida y `rerank` con la
Ranking API) y `gcp-semantic` (híbrida + VertexRanker), con informe en `evals/reports/gcp/`. Una
ejecución compara motores de una sola nube.

**Resultados:** solo locales (26 tests del adaptador y 4 de composición; suite completa en verde).
La comparativa con el golden dataset y la comprobación de la degradación silenciosa del
VertexRanker, en [pendientes](pendientes-cloud.md#fase-4-gcp).

### 4.G2 · Carril A: RAG Engine

```powershell
uv run pytest packages/genaipocs_core/tests/test_gcp_rag_retrieval.py services/retrieval/tests/test_retrieval_cloud.py
# Con coste (pendientes-cloud.md): corpus de la 3.G3 importados, y en .env o en el shell
#   RETRIEVAL__MANAGED=rag_engine, GCP_RAG_ENGINE__GENERATION_MODEL=gemini-3.5-flash-lite
uv run uvicorn retrieval.app:create_app --factory --host 127.0.0.1 --port 8010   # /managed/*
```

[`adapters/gcp_rag_retrieval.py`](../packages/genaipocs_core/src/genaipocs_core/adapters/gcp_rag_retrieval.py)
cumple el mismo `ManagedKnowledgePort` que Bedrock KB y Foundry IQ:

| | Bedrock KB | Foundry IQ | RAG Engine |
|---|---|---|---|
| `retrieve` | `Retrieve` con filtro ACL | `retrieve` de la knowledge base con `filterAddOn` | `retrieve_contexts`, **una petición por corpus** permitido y fusión RRF |
| `answer` | `RetrieveAndGenerate` (modelo por ARN) | Agent Service + MCP | Gemini con `Retrieval(vertex_rag_store)` en la región del corpus |
| Citas | `citations[].span` en caracteres | Anotaciones `url_citation` | `grounding_supports[].segment` en **bytes UTF-8** |
| ACL | Filtro por metadatos + comprobación | Knowledge source por audiencia | **Corpus por ACL** + prefijo de la URI (`gs://<bucket>/<acl>/`) |
| Filtros por petición | Sí | Rechazados en `answer` | **Rechazados** (filtro en preview, sin metadatos) |
| `HYBRID` | Según el almacén | — | Rechazado (`RagManagedDb` es KNN) |
| Abstención | Sin citas o guardrail | `I don't know` o sin consulta a la KB | Sin `grounding_supports`, o respuesta bloqueada por seguridad |

Decisiones:

- **La ACL sale del corpus y se comprueba en la ruta**: se pregunta solo a los corpus del scope y
  cada fragmento debe estar en `gs://<bucket>/<acl>/<tipo>/<id>.md` con la ACL de ese corpus. Un
  fragmento interno en el corpus público es un fallo de la partición: error, no resultado. El
  `document_id` sale de la ruta (el corpus no guarda metadatos), así que es comparable 1:1 con B/C;
  el título es el propio `document_id`, como el *fallback* de Bedrock.
- **Fusión por posición, no por score**: con dos corpus (scope interno) hay dos peticiones y sus
  distancias no se comparan entre almacenes ni con el reranker activado; RRF sobre posiciones no
  depende de la escala.
- **La generación no pasa por `LLMPort`**: igual que `RetrieveAndGenerate`, es el servicio el que
  recupera y genera. Instrucciones versionadas en `prompts/rag-engine-answer.md` (responder solo
  con los documentos, en el idioma de la pregunta, sin listas ni formato, o "I don't know"). Sin
  formato porque la validación exige que **todo** el texto no blanco esté cubierto por un
  segmento: viñetas o negritas sin cita harían rechazar la respuesta entera (política
  conservadora, como en Bedrock; se mide en la nube antes de relajarla).
- **Modelo y región explícitos**: `GCP_RAG_ENGINE__GENERATION_MODEL` vacío = solo `retrieve` (como
  `BEDROCK_KB__GENERATION_MODEL_ARN`); la generación va a `GCP_RAG_ENGINE__GENERATION_LOCATION`
  (por defecto la del corpus), no al endpoint `global` del chat. Si el modelo no se sirve en
  `europe-west4`, se ve en la primera llamada real (pendiente).
- `part_index` de los segmentos se interpreta sobre las partes de respuesta (sin las de
  razonamiento, que no llegan sin `include_thoughts`). A confirmar con una respuesta real.
- `GCP_RAG_ENGINE__RERANK_MODEL` activa la Ranking API **dentro** de RAG Engine
  (`rag_retrieval_config.ranking.rank_service`), la misma del carril B.

**Resultados:** solo locales (30 tests del adaptador con tildes en los segmentos, 5 de
composición; suite completa en verde). La validación real va a
[pendientes](pendientes-cloud.md#fase-4-gcp).

### 4.G3 · Carril A: Agent Search

```powershell
uv run python scripts/managed_ingestion.py gcp-search --source data/synthetic/knowledge-classified.jsonl   # dry-run
# Con coste (pendientes-cloud.md): agent_search_enabled = true, apply y después
uv run python scripts/managed_ingestion.py gcp-search --source data/synthetic/knowledge-classified.jsonl --apply
#   RETRIEVAL__MANAGED=agent_search → POST /managed/retrieve y /managed/answer
```

[`adapters/gcp_agent_search.py`](../packages/genaipocs_core/src/genaipocs_core/adapters/gcp_agent_search.py)
tiene la ingesta y el `ManagedKnowledgePort`; [`agent_search.tf`](../infra/terraform/gcp/agent_search.tf),
el data store (`eu`, troceo de 300 tokens), su esquema y el motor Enterprise con respuestas
generativas, detrás de `agent_search_enabled`.

**Ingesta** (`managed_ingestion.py gcp-search`): cada documento se sube como HTML a
`gs://<bucket>/agent-search/<acl>/<tipo>/<id>.html` (solo si cambia su MD5), se escribe un
`metadata.jsonl` con su `structData` (ACL, filtros del dominio y título) y se importa con
reconciliación **FULL**: lo que no está en el manifiesto se borra del data store. Un documento que
cambia de ACL conserva su id y solo cambia su `structData` y su URI; el HTML viejo se borra
después de importar. Es el mismo bucket que RAG Engine, con otro prefijo.

**Consulta:**

- `retrieve` = `search` en modo `CHUNKS` con el filtro `acl: ANY(...)` (más los del dominio) y
  `page_size = top_k`. Agent Search decide su propia mezcla léxico-semántica: el `mode` no cambia
  la petición.
- `answer` = `answer_query` con citas y con las abstenciones del servicio activadas (preguntas
  adversarias, *jailbreak*, sin intención de respuesta o sin contenido relevante). Un
  `answer_skipped_reasons` es abstención; un estado distinto de `SUCCEEDED`, 503; sin citas,
  abstención; texto sin cita, rechazo.

Decisiones:

- **ACL en dos capas** (decidido con Sergio): filtro del servidor sobre `structData.acl`, que aquí
  es GA (en RAG Engine está en preview y por eso se partió en corpus), y comprobación de cada
  fragmento por la ruta (`agent-search/<acl>/`) y por su `structData` si llega.
- **Filtros por petición, al servidor y comprobados**: viajan en la expresión del filtro y se
  vuelven a comprobar en el `structData` devuelto. Si no llega `structData`, no se pueden
  comprobar y la petición falla. Los valores con comillas o barras se rechazan: con ellos se
  podría cerrar la cadena e inyectar `OR acl: ANY("internal")` en el filtro.
- **HTML generado, no Markdown**: es lo que admite el troceo. El conversor es mínimo (títulos,
  listas y párrafos, todo escapado); el texto de los fragmentos lo extrae Agent Search del HTML.
- **Sin prompt propio**: `answer_query` usa el modelo `stable` de Google y sus abstenciones. Un
  *preamble* propio sería un prompt más que versionar; se añadiría solo si las evals lo piden.
- El endpoint es regional (`eu-discoveryengine.googleapis.com`): sin él, las peticiones a un data
  store de `eu` fallan.

**Resultados:** solo locales (35 tests del adaptador, 4 de composición y el dry-run de la ingesta
con el corpus de evals: 114 documentos públicos y 2 internos). La validación real va a
[pendientes](pendientes-cloud.md#fase-4-gcp).

### Comparativa del carril A en las tres nubes

| | Azure: Foundry IQ | AWS: Bedrock KB | GCP: RAG Engine | GCP: Agent Search |
|---|---|---|---|---|
| `retrieve` | Knowledge base de AI Search | `Retrieve` | `retrieve_contexts`, un corpus por petición | `search` en modo `CHUNKS` |
| `answer` | Agent Service + MCP | `RetrieveAndGenerate` | Gemini + herramienta de RAG Engine | `answer_query` |
| ACL | Knowledge source por audiencia (`baseFilter`) | Filtro por metadatos | **Corpus por ACL** + ruta | Filtro de `structData` (GA) + ruta + `structData` |
| Filtros por petición | Rechazados en `answer` | Sí | Rechazados | Sí, comprobados en `structData` |
| Citas | Anotaciones `url_citation` | Spans en caracteres | Segmentos en bytes UTF-8 | Citas en bytes UTF-8 |
| Abstención | `I don't know` o sin consulta a la KB | Sin citas o guardrail | Sin soportes o bloqueo | `answer_skipped_reasons` o sin citas |
| Prompt | Instrucciones del agente (versionadas) | El de la KB | `rag-engine-answer` (versionado) | Ninguno (modelo `stable`) |
| Coste fijo | AI Search Basic (~70 €/mes) | ~0 | Spanner por horas (Basic) | 0 (por consulta) |

### Decisiones y límites de la pasada

- **El mismo contrato en tres nubes**: `RetrievalService`, `RetrievalPort`, `RerankerPort` y
  `ManagedKnowledgePort` no han cambiado. GCP son tres adaptadores (`gcp_retrieval.py`,
  `gcp_rag_retrieval.py`, `gcp_agent_search.py`), su composición explícita y `agent_search.tf`.
- **Lo que la verificación previa cambió**: la Ranking API como reranker por defecto (el
  VertexRanker integrado degrada en silencio), la 4.G2 partida en dos, `agent_search` en lugar de
  `vertex_search`, una petición por corpus en RAG Engine y HTML en lugar de Markdown en Agent
  Search.
- **Regla común a los tres adaptadores**: la ACL se aplica en el servidor y se vuelve a comprobar
  en cada resultado; lo que no se puede garantizar (filtros sin metadatos, `HYBRID` sin soporte,
  varios corpus al generar) se rechaza en lugar de ignorarse; texto generado sin cita, rechazo.
- **Descartado por ahora**: la recuperación entre corpus de RAG Engine (`AsyncRetrieveContexts` y
  `AskContexts`, en v1beta1) y un *preamble* propio para `answer_query`; se reconsideran si las
  evals en la nube lo piden.
- **Límites conocidos**: el formato real del score del batch de Agent Retrieval, `part_index` de
  los segmentos de Gemini, `struct_data` en los fragmentos de Agent Search y qué modelos de
  Gemini sirven la herramienta de RAG Engine en `europe-west4` están sin confirmar: van a
  [pendientes](pendientes-cloud.md#fase-4-gcp) con su forma de comprobarlo.

<a id="paridad-pasada-4p"></a>

## Paridad (pasada 4.P)

**Objetivo:** buscar en la **base de datos que ya se opera** en lugar de en un buscador aparte, con
el mismo `RetrievalPort` en las tres nubes: PostgreSQL con vectores (Aurora, Flexible Server con
DiskANN y AlloyDB con ScaNN) y Cosmos DB for NoSQL. La verificación previa destapó además un
**hueco de paridad**: AWS no tenía carril B en este servicio. El caso de uso, la ACL y las citas no
cambian. Coste 0: Docker y dobles; lo real va a [pendientes](pendientes-cloud.md).

| Subfase | Commit | Qué |
|---|---|---|
| 4.P1 | `03ec47f` | `PgRetrieval`: léxico (`tsvector`), vector (HNSW) e híbrida (RRF) en una consulta SQL, ACL y padres; `RETRIEVAL__BACKEND=pgvector` |
| 4.P2 | `b6234f7` | Índice ANN de cada nube (HNSW, DiskANN, ScaNN: DDL y parámetros de sesión, `provision_vector_index.py`) y PostgreSQL sin contraseña (Entra ID, IAM de RDS, IAM de AlloyDB) |
| 4.P3 | `b7c92ac` | Terraform de Aurora serverless, Flexible Server y AlloyDB (`vector_db_enabled`, desactivado), solo IAM y TLS, acceso para una IP; Aurora probada en el AWS Emulator |
| 4.P4 | `a038512` | Cosmos DB for NoSQL: `CosmosVectorStore` (ingesta) y `CosmosRetrieval` (vector DiskANN, BM25 y RRF en el servidor), emulador vNext fijado con candado de EULA |
| 4.P5 | `c8ba2e7` | Terraform de Cosmos DB (`cosmos_enabled`, desactivado): cuenta serverless solo con Entra ID, contenedor con `azapi` y las políticas de Python, rol de datos y full-text en español (preview) |
| 4.P6 | `3de98be` | Comparativa con el golden de la fase 5: los mismos chunks en memoria, en PostgreSQL y en el emulador de Cosmos (`--engine pgvector --engine cosmos`) |
| 4.P7 | (este) | Cierre: comparativa de las tres nubes, decisiones y límites, preguntas y respuestas, pendientes y estado |

```mermaid
flowchart LR
  API["Servicio retrieval"] --> RS["RetrievalService"]
  RS -->|"RetrievalPort"| PG["PgRetrieval"]
  PG -->|"una consulta SQL"| DB[("knowledge_chunks<br/>tsvector + vector")]
  RS -->|"RetrievalPort"| CR["CosmosRetrieval"]
  CR -->|"una consulta NoSQL"| CO[("Contenedor de Cosmos DB<br/>texto por idioma + vector")]
  W["Worker de ingesta"] -->|"PgVectorStore"| DB
  W -->|"CosmosVectorStore"| CO
```

| Pieza | Dónde vive | Qué hace |
|---|---|---|
| Columna de texto completo | `migrations/versions/0010_knowledge_full_text.py`, `tables.py` | `search_vector`, generada por PostgreSQL (diccionario `spanish`, `english` o `simple` según `language`, con el título delante), e índice GIN |
| Adaptador | `adapters/postgres/retrieval.py` | `PgRetrieval` (`RetrievalPort`): `bm25`, `vector`, `hybrid` y `get` (con padres reconstruidos) |
| Composición | `services/retrieval/src/retrieval/cloud.py`, `settings.py` | `RETRIEVAL__BACKEND=pgvector` con cualquier encoder (hashing en local; en la nube, el de la ingesta) |
| Índice ANN | `adapters/postgres/vector_index.py`, `scripts/provision_vector_index.py` | DDL y parámetros de sesión de HNSW, DiskANN y ScaNN (`POSTGRES__VECTOR_INDEX`) |
| Conexión sin contraseña | `adapters/postgres/auth.py`, `database.py`, `migrations/env.py` | Token de la nube como contraseña de cada conexión nueva y TLS (`POSTGRES__AUTH`, `POSTGRES__SSL`) |
| Cosmos DB for NoSQL | `adapters/cosmos.py`, `scripts/provision_cosmos_container.py`, perfil `cosmos` | Almacén e ingesta (`INDEXER__VECTOR_STORE=cosmos`) y búsqueda (`RETRIEVAL__BACKEND=cosmos`); políticas del contenedor en `container_definition` |
| Cosmos DB en Azure | `infra/terraform/azure/cosmos.tf`, `cosmos_container.json` | Cuenta serverless, base de datos, contenedor (`azapi`) y rol de datos con `cosmos_enabled`; output `cosmos` con `COSMOS__*` |
| Base de datos de cada nube | `infra/terraform/{aws,azure,gcp}/vector_db.tf` | Aurora serverless, Flexible Server y AlloyDB con `vector_db_enabled` (desactivado); output `vector_db` con `POSTGRES__HOST` y `POSTGRES__USER` |

### Verificación previa (07-12-2026)

| Comprobado | Resultado | Consecuencia |
|---|---|---|
| Carril B de AWS en `services/retrieval` | No existía: `RETRIEVAL__BACKEND` solo admitía `local`, `azure_search` y `gcp_vector_search`, y PostgreSQL solo se leía como instantánea en memoria | `PgRetrieval` en vivo cubre el hueco de AWS (Aurora) y sirve igual en Azure y GCP (4.P1) |
| pgvector en Docker | 0.8.7 (`iterative_scan` existe desde la 0.8) | Filtros en HNSW sin perder resultados |
| [pg_diskann](https://learn.microsoft.com/en-us/azure/postgresql/extensions/how-to-use-pgdiskann) (Flexible Server) | GA (0.6.x); se habilita con el parámetro `azure.extensions`; no hay imagen local | La 4.P2 genera el DDL y se prueba por el SQL; el índice real, en la nube |
| [ScaNN de AlloyDB](https://docs.cloud.google.com/alloydb/docs/ai/create-scann-index) | GA (`alloydb_scann`); no se crea sobre una tabla vacía o pequeña sin creación diferida | Índice después de la carga. AlloyDB Omni en local, **descartado** (su licencia gratuita es solo para desarrollo no comercial; decisión de Sergio) |
| [Aurora serverless](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html) | Escala a 0 ACU (`seconds_until_auto_pause` en el provider 6.75); un pool de conexiones abierto impide la pausa | Coste ~0 mientras está parada; el pool no debe retener conexiones ociosas (4.P3) |
| [Emulador vNext de Cosmos DB](https://learn.microsoft.com/en-us/azure/cosmos-db/emulator-linux) | GA (06-2026); solo índice DiskANN, **sin full-text ni híbrida**; la imagen `vnext-EN20261123` falla con producto escalar ([#394](https://github.com/Azure/azure-cosmos-db-emulator-docker/issues/394)); la imagen trae una **EULA** (`/EULA-Container.txt`) que la documentación no menciona | Imagen fijada y distancia coseno; full-text y RRF, con dobles y en la nube. EULA aceptada por Sergio (07-12-2026) con candado `COSMOS_ACCEPT_EULA` (4.P4) |
| [Full-text e híbrida de Cosmos DB](https://learn.microsoft.com/en-us/azure/cosmos-db/gen-ai/hybrid-search) | GA en inglés; español en preview; `ORDER BY RANK RRF(...)` exige `TOP` | El corpus en español depende de una preview: riesgo documentado |
| asyncpg 0.31 | `password` admite una función, también asíncrona, a la que llama en cada conexión nueva | El token se pide por conexión; SQLAlchemy lo pasa con `connect_args` sin cambiar la URL |
| [IAM de AlloyDB](https://docs.cloud.google.com/alloydb/docs/connect-iam) | La contraseña es un token de acceso OAuth 2.0 (ámbito opcional `alloydb.login`); usuario = correo (sin `.gserviceaccount.com` en una cuenta de servicio); flag `alloydb.iam_authentication` | `POSTGRES__AUTH=gcp` sin el conector de AlloyDB (no se añade dependencia) |
| Parámetros de búsqueda | DiskANN: `diskann.l_value_is` (100) y `diskann.iterative_search` (`relaxed_order` por defecto); ScaNN: `scann.num_leaves_to_search` (1 % de las hojas), sin parámetro de filtrado documentado en la página oficial | `session_settings` por índice; el filtrado de ScaNN se comprueba en la nube |
| `azurerm_cosmosdb_sql_container` (4.81) | Sin `vector_embedding_policy` ni `full_text_policy` | Contenedor con `azapi` (4.P5) |
| [GraphRAG de Bedrock KB](https://docs.aws.amazon.com/bedrock/latest/userguide/knowledge-base-build-graphs.html) | GA, pero Neptune Analytics se cobra por horas; Azure no tiene equivalente gestionado y Spanner Graph exige la edición Enterprise | **Fuera de la 4.P** (decisión de Sergio, cambio del plan): pasa a la [fase 16+](plan-fases.md#fase-16--extras) |

### 4.P1 · Carril B en vivo sobre PostgreSQL

```powershell
docker compose up -d                                                 # PostgreSQL + RabbitMQ
uv run alembic -c packages/genaipocs_core/alembic.ini upgrade head   # 0010: search_vector
# Ingesta nativa con hashing del corpus clasificado (con ACL explícita)
uv run python -m indexer.producer --source data/synthetic/knowledge-classified.jsonl
uv run python -m indexer.worker
$env:RETRIEVAL__BACKEND = "pgvector"                                 # con RETRIEVAL__EMBEDDINGS=hashing
uv run uvicorn retrieval.app:create_app --factory --host 127.0.0.1 --port 8012
uv run pytest packages/genaipocs_core/tests/integration/test_pg_retrieval_live.py -m integration
```

- **Una consulta SQL por búsqueda.** Léxico: `search_vector @@ to_tsquery(...)`, ordenado por
  `ts_rank_cd`. Vector: `ORDER BY embedding <=> :embedding` con el índice HNSW, en un CTE
  `MATERIALIZED` que se reordena fuera (con `iterative_scan = relaxed_order`, el índice puede
  devolver los vecinos algo desordenados). Híbrida: las dos listas y `sum(1 / (60 + posición))`,
  el mismo RRF que AI Search y Agent Retrieval hacen en su servidor.
- **No es BM25.** `ts_rank_cd` premia la densidad de términos, pero no usa IDF ni satura la
  frecuencia. Hay extensiones para tener BM25 real dentro de PostgreSQL (ParadeDB `pg_search`,
  `pg_textsearch`), pero no están igual en los tres servicios gestionados. Por eso se mantiene
  `ts_rank_cd` y se mide en la comparativa (4.P6).
- **La consulta es un OR de palabras.** `plainto_tsquery` exigiría todas (AND), y una pregunta
  natural casi nunca casaría. Las palabras se extraen en Python (`[^\W_]+`), sin la sintaxis de
  `tsquery` que escriba el usuario, y `to_tsquery` las normaliza con el diccionario del idioma
  filtrado o, sin filtro, con los dos (`spanish || english`). Los diccionarios van como
  parámetros.
- **El texto completo lo calcula la base de datos.** `search_vector` es una columna generada: la
  ingesta (`PgVectorStore`) no cambia, y el texto de una fila y su índice léxico no pueden quedar
  desalineados.
- **ACL como en la nube.** Filtro `attributes->>'acl' = ANY(:acls)` en el `WHERE` (un chunk sin
  `acl` explícita no se devuelve), y la ACL y los filtros se vuelven a comprobar en cada fila.
- **Padres sin tabla nueva.** `<document_id>::parent` se reconstruye uniendo los chunks del
  documento en orden, y la estrategia `parent-child` del servicio funciona sin cambios.
- **Coste:** `pgvector` con hashing no llama a la nube (`/health` devuelve `cloud_calls: false`).
  Con un encoder de nube (el de la ingesta), sí.

Resultado (local, embeddings `hashing`, 07-12-2026): 116 documentos y 131 chunks indexados desde
`knowledge-classified.jsonl`; el servicio responde por HTTP en `bm25`, `vector`, `hybrid` y
`parent-child`. Para "refund policy candlelit" (`language=en`), los cuatro modos devuelven primero
`policy-candlelit-en` (en la híbrida, 0,0328 = 2/61: primero en las dos listas).

### 4.P2 · Índice ANN de cada nube y conexión sin contraseña

```powershell
uv run python scripts/provision_vector_index.py --index diskann              # dry-run: el SQL
uv run python scripts/provision_vector_index.py --index scann --rows 131     # num_leaves = 11
uv run python scripts/provision_vector_index.py --index hnsw --apply         # en Docker: idempotente
# En la nube (4.P3), sin contraseña:
$env:POSTGRES__AUTH = "aws"; $env:POSTGRES__SSL = "require"; $env:POSTGRES__PASSWORD = ""
uv run alembic -c packages/genaipocs_core/alembic.ini upgrade head          # también con token
uv run python scripts/provision_vector_index.py --index hnsw --apply
```

- **La consulta no cambia; cambian el índice y sus parámetros.** Los tres índices usan el mismo
  operador (`<=>`, coseno). `POSTGRES__VECTOR_INDEX` decide qué `SET LOCAL` pone `PgRetrieval` en
  cada búsqueda: `hnsw.ef_search` y `hnsw.iterative_scan` en pgvector, `diskann.l_value_is` y
  `diskann.iterative_search` en Flexible Server, y nada en AlloyDB (ScaNN se ajusta solo con el 1 %
  de las hojas). La lista de candidatos nunca es menor que `top_k`.
- **Cambiar de índice sin ventana sin índice.** El script crea el nuevo (`CONCURRENTLY`: la ingesta
  sigue escribiendo) y después borra los otros, en *autocommit* y sin `statement_timeout`. ScaNN es
  la excepción: Google no documenta `CONCURRENTLY` y su modo AUTO exige 10 000 filas (o la creación
  diferida, en preview), así que va en MANUAL con √filas hojas y bloquea las escrituras mientras se
  construye. Desde ese momento el índice vectorial de la nube no lo gestiona Alembic (la 0003 crea
  el HNSW de Docker).
- **La contraseña es una función.** asyncpg llama a `password()` en cada conexión nueva, así que el
  pool nunca reutiliza un token caducado: el de RDS dura 15 minutos y el de Entra ID, una hora. El
  token de RDS se firma en local (SigV4, sin llamada de red); los de Entra ID y Google los cachea
  su SDK. Los SDK son síncronos y van en `asyncio.to_thread`.
- **El token viaja como contraseña:** la configuración rechaza `POSTGRES__AUTH` sin TLS y con una
  contraseña estática a la vez. `verify-full` necesita la CA de cada nube (`POSTGRES__SSL_ROOT_CERT`):
  RDS y AlloyDB firman con CA propias que no están en el almacén del sistema.
- **Alcance:** usan el token `create_engine` (servicios, worker y retrieval) y Alembic. Los scripts
  de carga con asyncpg directo, el psycopg de LlamaIndex y los checkpoints de LangGraph siguen con
  contraseña: se igualan al desplegar (fase 13).

Resultado (local, 07-12-2026): `--apply` de HNSW contra Docker es idempotente (crea si falta,
borra DiskANN y ScaNN si existen y `ANALYZE`) y `alembic check` sigue sin diferencias. Un test de
integración conecta con la contraseña servida por una función asíncrona (el mismo camino que los
tokens) y otro comprueba que los parámetros de DiskANN en un servidor sin `pg_diskann` no rompen la
consulta. Los tokens de las tres nubes se prueban con dobles de sus SDK.


### 4.P3 · La base de datos de cada nube en Terraform

```powershell
# infra/terraform/<nube>/terraform.tfvars (ver .example); coste por horas: solo efímero
vector_db_enabled     = true
vector_db_client_cidr = "203.0.113.7/32"                      # tu IP pública, nunca 0.0.0.0/0
terraform test                                                # plan simulado de las tres nubes
terraform test -test-directory=tests-emulator                 # AWS: apply y destroy reales en el emulador
terraform output vector_db                                    # POSTGRES__HOST, __DATABASE, __USER
```

| | AWS | Azure | GCP |
|---|---|---|---|
| Servicio | Aurora PostgreSQL serverless v2 (17.4) | Flexible Server (17), Burstable B1ms | AlloyDB (POSTGRES_17), primaria zonal de 2 vCPU |
| Índice | HNSW (pgvector) | DiskANN (`azure.extensions = VECTOR,PG_DISKANN`) | ScaNN (`alloydb_scann`) |
| Identidad | IAM de RDS: política `rds-db:connect` y `GRANT rds_iam` (a mano, con el usuario maestro de Secrets Manager) | Solo Entra ID: quien despliega es el administrador | Solo IAM: usuario de la cuenta de servicio de la app y desarrolladores como `alloydbsuperuser` |
| Red | VPC por defecto, `publicly_accessible`, grupo de seguridad para una IP | Pública con regla de firewall para el rango del CIDR | PSC (sin VPC) e IP pública con red autorizada, sin Auth Proxy |
| TLS | `rds.force_ssl = 1` | `require_secure_transport` (por defecto) | `ENCRYPTED_ONLY` |
| Coste orientativo | ~0 en pausa (0 ACU tras 5 min); ~0,15 $/ACU·h encendida | ~0,02 $/h + disco (~17 $/mes) | ~0,3 $/h (~220 $/mes); o clúster TRIAL gratis 30 días |

- **Tres bases de datos, un adaptador.** Lo que cambia entre nubes está en Terraform y en tres
  variables (`POSTGRES__AUTH`, `POSTGRES__VECTOR_INDEX`, `POSTGRES__HOST`); `PgRetrieval` y la
  ingesta son los mismos.
- **Ninguna contraseña de aplicación existe.** Aurora guarda la del usuario maestro en Secrets
  Manager (`manage_master_user_password`: nunca en el estado ni en el `.env`) y solo sirve para el
  alta del usuario IAM; Flexible Server y AlloyDB ni siquiera tienen contraseña
  (`password_auth_enabled = false`, `alloydb.iam_authentication`).
- **Pública, pero para una IP y con TLS.** Hasta las fases 13–15 no hay red privada ni servicios
  desplegados que la usen: se prueba desde el equipo de quien despliega. Una `precondition` rechaza
  un CIDR inválido o `0.0.0.0/0` en las tres nubes.
- **Aurora es la única que escala a cero.** Con `min_capacity = 0` se pausa tras 5 minutos sin
  conexiones; Flexible Server se puede parar 7 días (el disco se sigue pagando) y AlloyDB cobra por
  horas mientras existe. Por eso las tres van desactivadas y son efímeras.
- **AlloyDB sin VPC.** Private Service Connect en lugar de emparejar la VPC (no hay rangos que
  reservar) y la IP pública, que exige `password.enforce_complexity` aunque no haya contraseñas.
  AlloyDB no tiene recurso de base de datos: se usa `postgres` (o `CREATE DATABASE`).
- **`for_each` con claves fijas.** Los permisos de login de AlloyDB se indexan por `app` y por el
  miembro de cada desarrollador, no por el correo de la cuenta de servicio: en un proyecto nuevo
  ese correo no se conoce en el plan y `for_each` no admite claves desconocidas.

Resultado (07-12-2026): `terraform test` de las tres nubes en verde (plan simulado: desactivado por
defecto, `precondition` de la IP y del administrador, IAM, TLS, red y outputs). Aurora entra en el
`apply` y `destroy` **reales** del AWS Emulator (`run "vector_db"`, 8/8): el emulador validó el
nombre del usuario maestro como AWS (`MasterUsername` solo admite letras y números; `genaipocs_admin`
fallaba) y se corrigió antes de llegar a la nube.


### 4.P4 · Cosmos DB for NoSQL: la base de datos de documentos como buscador

```powershell
# .env: COSMOS_ACCEPT_EULA=Y (solo si aceptas la EULA del emulador)
docker compose up -d ; docker compose --profile cosmos up -d          # PostgreSQL (ledger) + Cosmos
$env:COSMOS__ENDPOINT = "http://127.0.0.1:8081/"; $env:COSMOS__EMULATOR = "true"
uv run python scripts/provision_cosmos_container.py --apply          # base de datos y contenedor
$env:INDEXER__VECTOR_STORE = "cosmos"
uv run python -m indexer.producer --source data/synthetic/knowledge-classified.jsonl
uv run python -m indexer.worker
$env:RETRIEVAL__BACKEND = "cosmos"
uv run uvicorn retrieval.app:create_app --factory --host 127.0.0.1 --port 8013
uv run pytest packages/genaipocs_core/tests/integration/test_cosmos_live.py -m integration
```

| Modo | PostgreSQL (`PgRetrieval`) | Cosmos DB (`CosmosRetrieval`) |
|---|---|---|
| Vector | `<=>` con HNSW, DiskANN o ScaNN | `VectorDistance` con DiskANN (similitud coseno) |
| Léxico | `ts_rank_cd` sobre `tsvector` (no es BM25) | `FullTextScore`: **BM25** con *stemming* por idioma |
| Híbrida | RRF escrito en SQL | `ORDER BY RANK RRF(...)` del motor |
| Idioma | Columna generada con el diccionario de cada fila | Un campo por idioma (`text_es`, `text_en`) con su idioma en la política full-text |
| Padres | Unión de los chunks del documento | Consulta a una sola partición (`/document_id`) |
| Local | pgvector en Docker (todo) | Emulador vNext (solo vector) |

- **Una base de datos de documentos que también busca.** Si el dato operacional vive en Cosmos DB
  (el papel de DynamoDB en AWS o Firestore en GCP), buscar ahí evita copiar los chunks a un
  buscador aparte. El coste es por RU (serverless: sin coste fijo). DocumentDB y Firestore también
  tienen índice vectorial, pero no full-text con BM25 ni híbrida en el motor: se documentan como
  equivalentes de solo vector.
- **Partición por documento.** La clave `/document_id` sale del id del chunk (`<documento>::0003`)
  y no de los metadatos, así que el borrado (que solo recibe ids) siempre encuentra la partición.
  Los chunks de un documento se escriben en un *batch* transaccional: o todos o ninguno.
- **El idioma es una propiedad de la ruta.** La política full-text fija un idioma por campo; por
  eso el texto (con el título delante) va a `text_es` o `text_en`, y sin filtro de idioma se fusionan
  los dos con `RRF`. El español está en **preview** (hay que activar la función en la cuenta).
- **El score de un `ORDER BY RANK` no siempre se puede leer.** El vector devuelve la similitud y
  un `FullTextScore` solo se puede proyectar; con `RRF` Cosmos devuelve el orden, no el valor de la
  fusión. En esos casos el score es `1 / (60 + posición)`: el orden es el del motor.
- **Sin inyección.** Los valores de los filtros, los términos y el vector van como parámetros; los
  nombres de las propiedades se validan (solo las claves de `FILTER_KEYS` en el servicio). La ACL,
  en el `WHERE` y comprobada otra vez en cada resultado.
- **El emulador no es Cosmos DB.** No comprueba la clave (el adaptador usa una ficticia: no hace
  falta versionar la clave pública), acepta la política full-text pero no la guarda y
  `FullTextScore`/`RRF` dan un error 500. Por eso léxico e híbrida fallan de forma explícita
  (`RetrievalUnavailableError`, HTTP 503) en lugar de convertirse en búsqueda vectorial sin avisar.
- **El DiskANN del emulador filtra después.** Con 6 chunks y `TOP 3`, filtrar por un documento
  con 2 chunks devolvía 1: toma los 3 vecinos de todo el contenedor y después aplica el `WHERE` (lo
  mismo que resuelve `iterative_scan` en pgvector). En el emulador la distancia es exacta
  (`VectorDistance(..., true)`, fuerza bruta, válida con pocos datos); en la nube, DiskANN, y queda
  comprobar que llena `top_k` con filtros.

Resultado (local, embeddings `hashing`, 07-12-2026): el worker indexó 116 documentos y 131 chunks
en el emulador (los mismos que en pgvector) y el servicio responde por HTTP con
`cloud_calls: false`. Para "refund policy candlelit" (`language=en`), `vector` devuelve primero
`policy-candlelit-en` (similitud 0,478), `hybrid` responde 503 con el motivo y
`/sources/policy-candlelit-en::parent` reconstruye el documento. 15 tests unitarios (SQL de cada
modo, parámetros, ACL, scores, *batches*) y 7 de integración contra el emulador.


### 4.P5 · Cosmos DB en Terraform

```powershell
uv run python scripts/provision_cosmos_container.py --write   # políticas de Python → cosmos_container.json
# infra/terraform/azure/terraform.tfvars: cosmos_enabled = true, cosmos_client_cidr = "<tu IP>/32"
terraform test                                                  # plan simulado (en infra/terraform/azure)
terraform output cosmos                                         # COSMOS__ENDPOINT, __DATABASE, __CONTAINER
```

| Recurso | Cómo | Por qué |
|---|---|---|
| Cuenta | `azurerm_cosmosdb_account`, `EnableServerless` | Sin coste fijo: se paga por RU y GB (céntimos con el corpus) |
| Autenticación | `local_authentication_enabled = false` | Ninguna clave existe; las identidades usan Entra ID |
| Permisos | `azurerm_cosmosdb_sql_role_assignment`, rol *Built-in Data Contributor* (`...0002`) | RBAC del plano de datos de Cosmos: lee y escribe ítems, no crea contenedores |
| Red | `ip_range_filter` con `cosmos_client_cidr` | Pública solo para una IP hasta la fase 14 |
| Base de datos | `azurerm_cosmosdb_sql_database` sin throughput | En serverless no hay throughput compartido (y el vector no lo admite) |
| Contenedor | `azapi_resource` (API `2026-03-15`) con `cosmos_container.json` | azurerm 4.81 no modela las políticas vectorial y full-text |
| Español | `azapi_update_resource` con `EnableNoSQLFullTextSearchPreviewFeatures` | azurerm valida las capabilities contra una lista cerrada que no la incluye |

- **Una sola fuente para las políticas.** `container_definition` (Python) genera
  `cosmos_container.json`, que lee Terraform; el emulador usa la misma función. Un test de
  Python falla si el JSON se queda atrás, y el de Terraform comprueba que el contenedor lleva esas
  políticas. La política vectorial es **inmutable**: cambiar dimensiones recrea el contenedor.
- **Quien crea y quien usa.** Terraform (plano de control) crea cuenta, base de datos y
  contenedor; las aplicaciones solo tienen el rol de datos. Es el mismo reparto que el índice de AI
  Search (lo crea un script con permisos de administración) frente a la app (lector).
- **La capability de la preview por ARM.** azurerm rechaza el nombre en el plan. Se envía la
  lista completa con `azapi_update_resource` (un PATCH de la propiedad: sin `EnableServerless` la
  cuenta no sería válida) y azurerm ignora los cambios de `capabilities`. El nombre sale de ejemplos
  de la comunidad, no de la documentación: se comprueba en el primer `apply`.
- **DiskANN necesita 1000 vectores.** Por debajo, Cosmos hace una búsqueda completa (exacta) y
  cobra más RU: con los 131 chunks del corpus, la nube también buscará por fuerza bruta.

Resultado (07-12-2026): `terraform test` de Azure 38/38 (4 de Cosmos: desactivado por defecto,
`precondition` de la IP, cuenta sin claves y serverless, contenedor con las políticas de Python,
rol de datos, output y la variante sin la preview). El provider azapi 2.13 incluye el esquema de
`containers@2026-03-15`.


### 4.P6 · Comparativa con las mismas evals

```powershell
docker compose up -d ; docker compose --profile cosmos up -d   # PostgreSQL y emulador de Cosmos
uv run python -m rag_evals.retrieval_eval --engine native --engine pgvector --engine cosmos
# → evals/reports/retrieval-databases.{md,json} (el baseline de la CI, retrieval.json, no cambia)
```

Los motores `pgvector` y `cosmos` (`rag_evals/databases.py`) cargan **los mismos chunks y
vectores** que `native` (corpus congelado de la fase 5, `hashing`) en un índice temporal
(`evals-<uuid>`) y lo borran al terminar: solo cambia cómo busca cada motor. Golden v2: 144
preguntas (114 con respuesta), top_k = 5, candidate_k = 20, coste 0.

| Motor | Estrategia | Hit@1 | Hit@5 | MRR | nDCG@5 | Fugas ACL | Vacías (sin respuesta) | p50 ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| native (memoria) | bm25 | 0,895 | 1,000 | 0,924 | 0,852 | 0 | 3/30 | 1,1 |
| native (memoria) | vector | 0,947 | 1,000 | 0,974 | 0,897 | 0 | 2/30 | 0,2 |
| native (memoria) | hybrid | 0,912 | 1,000 | 0,953 | 0,875 | 0 | 2/30 | 1,4 |
| pgvector | bm25 (`ts_rank_cd`) | 0,939 | 0,983 | 0,954 | 0,875 | 0 | 10/30 | 4,8 |
| pgvector | vector | 0,947 | 1,000 | 0,974 | 0,897 | 0 | 2/30 | 5,8 |
| pgvector | hybrid | **0,965** | 1,000 | **0,981** | **0,901** | 0 | 2/30 | 6,6 |
| pgvector | parent-child | 0,965 | 1,000 | 0,981 | 0,901 | 0 | 2/30 | 71,9 |
| cosmos (emulador) | vector | 0,947 | 1,000 | 0,974 | 0,897 | 0 | 2/30 | 33,9 |

(Todas las filas, `rerank` incluida, en [`evals/reports/retrieval-databases.md`](../evals/reports/retrieval-databases.md).
Latencias medidas en este equipo, solo orientativas; las de Cosmos son de un emulador con
distancia exacta.)

- **El vector es idéntico en los tres motores** (MRR 0,974): mismos vectores y búsqueda exacta o
  casi (HNSW con 131 chunks), mismo resultado. Es la prueba de que el arnés compara motores y no
  datos distintos. Con `hashing` el vector valida el arnés, no la calidad semántica.
- **La híbrida de PostgreSQL es la mejor del local** (MRR 0,981 frente a 0,953 en memoria): las
  dos listas se fusionan igual (RRF), pero la léxica de PostgreSQL (con *stemming* por idioma)
  ordena mejor en español (MRR 0,962 frente a 0,906 en ese segmento).
- **`ts_rank_cd` no es BM25 y se nota.** Falla 2 preguntas sobre «Los Angeles» en español: sin
  filtro de idioma, el diccionario inglés conserva «los» junto a «angel» y la densidad de
  cobertura premia los eventos donde aparecen seguidos, por encima de la FAQ (BM25 pondera por
  IDF y no cae). La híbrida lo compensa (la FAQ sube con el vector). A cambio, al exigir alguna
  palabra en común, se abstiene más en las preguntas sin respuesta (10 de 30 vacías frente a 3).
- **`parent-child` en PostgreSQL es lento (72 ms)**: el servicio pide cada padre por separado (un
  `get` por candidato, hasta 20) y cada uno reconstruye el documento con una consulta. Es un
  N+1; en producción, un `get` por lotes o padres materializados. No cambia la calidad.
- **Cosmos solo puede compararse en vector** en local; su BM25 (que sí es BM25) y su RRF, en la
  nube (pendientes de la 4.P5), con las mismas evals.

### Comparativa de las tres nubes

El carril B de la pasada es **el mismo código en las tres nubes**: `PgRetrieval` cambia solo el
índice ANN (`POSTGRES__VECTOR_INDEX`) y la autenticación (`POSTGRES__AUTH`); `CosmosRetrieval` es
de Azure, y en AWS y GCP su papel lo harían DocumentDB y Firestore, sin adaptador.

| | AWS | Azure | GCP |
|---|---|---|---|
| PostgreSQL gestionado con vectores (4.P3) | Aurora PostgreSQL serverless v2 (pausa a 0 ACU) | Flexible Server (Burstable B1ms) | AlloyDB (clúster TRIAL); Cloud SQL como alternativa |
| Índice ANN (4.P2) | HNSW de pgvector (`hnsw.iterative_scan`) | DiskANN (`pg_diskann`: `diskann.l_value_is`, `relaxed_order`) | ScaNN (`alloydb_scann`, creado después de la carga) |
| Búsqueda léxica | `tsvector` + `ts_rank_cd` (igual en las tres: es PostgreSQL) | Igual | Igual |
| Conexión sin contraseña (4.P2) | Token de IAM de RDS (15 min, rol `rds_iam`) | Token de Entra ID (`pgaadauth_create_principal`) | Token OAuth de IAM de AlloyDB (usuario = correo) |
| Base de datos de documentos con vectores | DocumentDB (solo vector; sin adaptador) | **Cosmos DB for NoSQL**: vector DiskANN, BM25 y RRF en el motor (4.P4) | Firestore (solo vector KNN; sin adaptador) |
| Terraform (desactivado por defecto) | `vector_db.tf` | `vector_db.tf`, `cosmos.tf` (contenedor con `azapi`) | `vector_db.tf` |
| Local, coste 0 | pgvector en Docker (todo); Aurora en el AWS Emulator (plan y apply) | pgvector en Docker; emulador vNext de Cosmos (solo vector, EULA) | pgvector en Docker (sin AlloyDB Omni) |

Por carriles: el **A** (Foundry IQ, Bedrock KB, RAG Engine y Agent Search) no cambia en la 4.P;
el **B** suma `pgvector` y `cosmos` a `RETRIEVAL__BACKEND` (antes: `local`, `azure_search` y
`gcp_vector_search`), y con ello AWS tiene por fin un carril B en el servicio; el **C**
(LlamaIndex, 4.2) se queda como estaba: sus integraciones de PostgreSQL y Cosmos DB no aportan
nada que los puertos no hagan ya.

### Decisiones y límites

- **Buscar en la base de datos que ya se opera**: un sistema menos que pagar, asegurar y
  sincronizar, y la ACL en el mismo `WHERE` que el resto de los datos. El precio: sin ranker
  semántico integrado (el reranker va aparte, con `RerankerPort`), y la relevancia léxica depende del motor (`ts_rank_cd` no es
  BM25: 2 fallos sobre «Los Angeles» en la 4.P6 que la híbrida compensa).
- **Errores explícitos, no degradaciones silenciosas**: el emulador de Cosmos no tiene full-text
  ni RRF, así que `bm25` y `hybrid` responden 503 con el motivo en lugar de caer a vector; y en el
  emulador se pide distancia exacta porque su DiskANN filtra después del `TOP` y perdía resultados.
- **El contrato del contenedor vive en Python**: `container_definition` genera
  `cosmos_container.json` y un test comprueba que Terraform aplica lo mismo; la política vectorial
  es inmutable y cambiarla obliga a recrear y reindexar.
- **Descartado o aplazado**: GraphRAG pasa a la [fase 16+](plan-fases.md#fase-16--extras) (Neptune
  Analytics por horas, sin equivalente gestionado en Azure; cambio del plan); AlloyDB Omni en local
  (licencia de desarrollo no comercial); adaptadores de DocumentDB y Firestore (solo vector, nada
  que Cosmos no enseñe ya). `parent-child` en PostgreSQL es un N+1 (72 ms): un `get` por lotes
  queda para cuando la latencia lo pida.
- **Límites conocidos**: DiskANN de Cosmos solo construye el índice desde ~1000 vectores (con 131
  chunks, también en la nube es búsqueda completa); el full-text en español es preview y el nombre
  de su *capability* (`EnableNoSQLFullTextSearchPreviewFeatures`) sale de ejemplos de la
  comunidad, no de la documentación; el filtrado de ScaNN y DiskANN con filtros selectivos, el
  alta de usuarios IAM y la pausa de Aurora se comprueban en la nube
  ([pendientes](pendientes-cloud.md#fase-4-paridad)).

## Pendiente con coste

- Azure: hecho (18-10-2026, [resultados](#resultados-en-azure-18-10-2026)).
- AWS: resincronizar Bedrock KB con ACL, habilitar Cohere Rerank y el modelo de generación de la KB
  y repetir la comparativa ([pendientes-cloud.md](pendientes-cloud.md)).
- GCP: Agent Retrieval con la Ranking API, RAG Engine y Agent Search, todos efímeros
  ([pendientes de la 4.G](pendientes-cloud.md#fase-4-gcp)).
- Paridad (4.P): PostgreSQL sin contraseña e índices gestionados en las tres nubes, Cosmos DB
  con BM25 e híbrida y la comparativa de la 4.P6 con embeddings reales, todo efímero
  ([pendientes de la 4.P](pendientes-cloud.md#fase-4-paridad)).

## Preguntas y respuestas

Las preguntas técnicas y de negocio/stakeholders de esta fase, con sus respuestas modelo, están en
[preguntas y respuestas · fase 4](preguntas-y-respuestas.md#fase-4).
