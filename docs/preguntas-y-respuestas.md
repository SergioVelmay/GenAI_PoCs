# Preguntas y respuestas (Q&A) · aprendizaje del proyecto Genaipocs

Recopilatorio único para aprender y repasar lo investigado y construido: preguntas técnicas y de
negocio/stakeholders de cada fase, con una respuesta modelo anclada en lo que hay en este repo. Los
docs de fase explican el detalle; aquí está lo esencial, en formato de pregunta y respuesta.

**Perspectiva:** la del AI Technical Lead del proyecto: 50 % liderazgo técnico (arquitectura,
decisiones, calidad, equipo) y 50 % negocio y gestión de stakeholders (impacto, coste, riesgo,
priorización, comunicación). Producción en **AWS**.

**Sin secciones por nube:** cada fase tiene sus preguntas técnicas y de negocio; las generales (del
gateway, de la arquitectura) no nombran ninguna nube, y las de Azure, AWS, GCP o de un framework
abierto lo dicen en la propia pregunta o en la respuesta.

## Índice

- [Cómo están construidas las respuestas](#como-responder) · [Chuleta Azure → AWS → GCP](#chuleta) · [Transversales: liderazgo y stakeholders](#transversales)
- Siglas, términos y librerías: [glosario e inventario](glosario.md) · Diagramas por niveles: [arquitectura](arquitectura.md)
- Fases: [0](#fase-0) · [1](#fase-1) · [2](#fase-2) · [3](#fase-3) · [4](#fase-4) · [5](#fase-5) · [6](#fase-6) · [7](#fase-7) · [8](#fase-8) · [checkpoint 8→9](#checkpoint-8-9) · [9](#fase-9) · [10](#fase-10) · [11](#fase-11) · [12](#fase-12) · [checkpoint 12→13](#checkpoint-12-13) · [checkpoint G→13](#checkpoint-g-13) · [checkpoint G→13 B](#checkpoint-g-13-b) · [checkpoint P→13](#checkpoint-p-13) · [14 A](#fase-14-a) · [S](#fase-s)

<a id="como-responder"></a>

## Cómo están construidas las respuestas

- **Técnica**: decisión → por qué → qué se sacrifica (trade-off) → cómo se verifica (un dato o un test concreto). Termina con una evidencia: "lo medí", "hay un test que lo demuestra".
- **Negocio**: problema de Genaipocs → impacto (KPI) → opciones con coste y riesgo → recomendación → cómo se mide el éxito. Primero la versión de 30 segundos; después, el detalle.
- **Nube**: primero AWS (producción de Genaipocs) y después el equivalente en Azure, la nube que mejor conozco, y en GCP si aporta. Así lo aprendido en una nube se traslada a las otras.
- "No lo sé, lo comprobaría así…" es mejor que inventar. Es lo mismo que pedimos al RAG: abstenerse antes que alucinar.

<a id="chuleta"></a>

## Chuleta Azure → AWS → GCP (lo que se usa en este repo)

Azure es la experiencia, AWS el rol y GCP la tercera nube de la pasada GCP. En GCP, Vertex AI se
presenta ahora como **Gemini Enterprise Agent Platform** (Agent Engine pasa a Agent Runtime); las
APIs y los recursos de Terraform pueden conservar el nombre antiguo. Las filas de GCP están
confirmadas en la pasada (fases 0–12, cerrada en la 12.G6), salvo lo que falta validar en la nube.

| Necesidad | Azure (experiencia) | AWS (rol) | GCP |
|---|---|---|---|
| Unidad de aislamiento y facturación | Suscripción + grupo de recursos | Cuenta (Organizations) | **Proyecto**: facturación, cuotas, APIs e IAM cuelgan de él |
| Cuenta de desarrollo y tope de gasto (G→13 B) | Prueba gratuita con límite de gasto; después, pago por uso con presupuestos | **Nueva experiencia**: proyecto con Builder ID, una región, `aws login` y **límite de gasto** duro; funciones avanzadas (irreversible) = Organizations e Identity Center con presupuestos | Prueba sin cobro automático; después, presupuestos sin tope duro (el crédito ya no cubre Gemini) |
| Habilitar un servicio | Resource providers (casi siempre automático) | Implícito | **Cada API por proyecto** (`google_project_service`); sin ella, `SERVICE_DISABLED` |
| Modelos | Azure OpenAI / AI Foundry | Bedrock (Converse API, perfiles de inferencia entre regiones) | Gemini en Agent Platform con `google-genai` (`gemini-4-hydrogen` / `gemini-3.5-flash-lite`; endpoint `global` o multirregión `eu`) |
| Prompt caching | Automático (prefijos ≥ 1024 tokens, escritura gratis) | Explícito con `cachePoint` (en Claude, escritura +25 %) | Implícito (≥ 4096, *best-effort*) o explícito con `CachedContent` (TTL, almacenamiento por hora; no en Gemini 4) |
| Embeddings (1024 dimensiones en las tres) | `text-embedding-3-small` en Azure OpenAI | Titan Text Embeddings V2 (`amazon.titan-embed-text-v2:0`) | `gemini-embedding-001` con `output_dimensionality` y `task_type` distinto para documento y consulta |
| Almacenamiento de objetos (documentos del carril A) | Blob Storage (Azurite en local) | S3 (AWS Emulator en local) | Cloud Storage (sin emulador oficial: dobles en memoria) |
| RAG gestionado | AI Search (indexer + skillset), Foundry IQ | Bedrock Knowledge Bases (S3 → S3 Vectors / OpenSearch) | RAG Engine (Cloud Storage → corpus en `RagManagedDb`; filtro por metadatos en preview), Agent Search (antes Vertex AI Search; respuestas citadas) |
| Vector store | AI Search, PostgreSQL + pgvector | S3 Vectors, OpenSearch, Aurora PostgreSQL + pgvector | Agent Retrieval (antes Vector Search 2.0: *collections* de objetos JSON), Cloud SQL / AlloyDB + pgvector |
| Vectores en PostgreSQL gestionado (4.P) | Flexible Server + pgvector y `pg_diskann` (DiskANN); Entra ID | Aurora PostgreSQL serverless v2 + pgvector (HNSW; pausa a 0 ACU); IAM de RDS | AlloyDB + `alloydb_scann` (ScaNN); IAM de AlloyDB |
| Base de datos de documentos con vectores (4.P) | Cosmos DB for NoSQL (DiskANN, BM25 con `FullTextScore`, `RRF`; emulador vNext solo vector) | DocumentDB (solo vector) | Firestore (vector KNN, solo vector) |
| Router de modelos gestionado (2.P) | Foundry model router (`model-router`: modo y subconjunto, 0,14–0,154 $/M de entrada) | Bedrock Intelligent Prompt Routing (dos modelos de una familia: Nova o Llama, sin Claude; 1 $ por 1000 peticiones) | Model Optimizer (experimental; preferencia calidad / equilibrio / coste) |
| Reranking | Semantic Ranker | Bedrock Rerank (Cohere, Amazon) | Ranking API (suelta) o VertexRanker integrado en Agent Retrieval |
| Agentes gestionados | Foundry Agent Service | Bedrock AgentCore (Runtime, Memory, Gateway, Identity); Bedrock Agents clásico en mantenimiento desde el 30-07-2026 | Agent Runtime (Sessions, Memory Bank) + ADK; Managed Agents API (Antigravity, Pre-GA) |
| Agente definido por configuración con tools en el backend (7.P) | Foundry Agent Service (prompt agent + *function tools*) | AgentCore harness (*inline functions*, `allowedTools`) | Managed Agents API (*custom functions*, Pre-GA) |
| Memoria a largo plazo con escritura directa (7.P) | Memoria de Foundry (preview: `create_memory`/`update_memory`, *scope*, TTL al crear) | AgentCore Memory (`BatchCreateMemoryRecords` en un *namespace*) | Memory Bank (`memories.create` con *scope*) |
| Identidad del agente desplegado | Identidad gestionada | Rol de IAM del AgentCore Runtime | Agent Identity (principal SPIFFE por agente) + política de acceso de IAM v3 por tool |
| Guardrails | Content Safety, Prompt Shields | Bedrock Guardrails | Model Armor, Sensitive Data Protection, *safety settings* de Gemini |
| Detección de PII (API aparte) | Azure Language (PII de texto) | Comprehend (`DetectPiiEntities`) | Sensitive Data Protection (`inspect_content`) |
| Gateway de APIs/MCP | API Management (AI Gateway) | API Gateway, AgentCore Gateway | Apigee (proxy MCP con `ParsePayload`), Agent Gateway + Agent Registry (salida gobernada; Cloud Run en Limited Preview) |
| Registro de servidores MCP (6.P) | API Center (`kind = mcp`, endpoint `v0.1/servers`; catálogo privado de Foundry en preview) | AWS Agent Registry (GA; registros `mcpServer` con aprobación) | Agent Registry (toolspec; obligatorio para Agent Gateway) |
| Política por tool y por argumento (6.P) | APIM: expresión C# sobre el JSON-RPC | AgentCore Policy (Cedar, deny por defecto, `LOG_ONLY`/`ENFORCE`) | IAM v3 por tool en Agent Gateway; Apigee (`ExtractVariables` + condición); Semantic Governance Policies (juez LLM, preview) |
| Token de usuario hacia un tercero (3LO, 6.P) | Credential manager de APIM (conexiones por usuario) | AgentCore Identity (`AUTHORIZATION_CODE`, token vault) | Agent Identity (auth provider `three_legged_oauth` + binding de Agent Registry) |
| Token de usuario hacia una API propia (OBO) | Entra On-Behalf-Of | AgentCore Identity (token exchange RFC 8693) | Sin OBO nativo: el gateway firma con `signJwt` de IAM (sin claves); Agent Identity (3LO) para terceros |
| Colas y eventos | Service Bus, Event Grid | SQS, SNS, EventBridge | Pub/Sub (temas + suscripciones, *dead-letter topic*), Eventarc |
| Aviso de documento publicado (3.P) | Event Grid (system topic del Storage) → Service Bus | S3 → EventBridge (`Object Created/Deleted`) → SQS | Notificación de Cloud Storage (`JSON_API_V1`) → Pub/Sub (Eventarc entrega por *push*) |
| Log tipo Kafka (3.P) | Event Hubs (protocolo Kafka; Entra ID con OAUTHBEARER) | MSK Serverless (IAM; privado en la VPC; sin API de temas) | Managed Service for Apache Kafka (token de Google; privado en la VPC) |
| Parsing de documentos con layout (3.P) | Document Intelligence `prebuilt-layout` (Content Understanding, sin nivel gratuito) | Bedrock Data Automation (API síncrona o asíncrona por S3), Textract | Document AI Layout Parser |
| Emuladores locales oficiales (checkpoint G→13) | Uno por servicio: Azurite (Storage, MIT; perfil `azure`), Service Bus 2.0.1 (EULA + SQL Server), Event Hubs, Cosmos DB; nada para AI Search, Foundry ni la IaC | **AWS Emulator** (casi todas las API en un proceso, CC0; perfil `aws`): SQS, S3, S3 Vectors, KB y `terraform apply` real (job `aws-emulator`). ElasticMQ (comunidad) para ejecutar los servicios con SQS | Emuladores de `gcloud`: Pub/Sub (perfil `pubsub`), Firestore, Datastore, Bigtable, Spanner; **sin Cloud Storage** |
| Rate limiting y caché en el borde | API Management (`llm-token-limit`, caché semántica), Azure Managed Redis | API Gateway (*usage plans*), WAF (*rate-based rules*), ElastiCache (Valkey/Redis) | Apigee (`LLMTokenQuota`), Cloud Armor (`throttle`, `rate_based_ban`; solo tras un ALB), Memorystore for Valkey (búsqueda vectorial sin `TEXT` ni `SORTBY`; IAM auth) |
| Autoescalado por cola | KEDA en Container Apps / AKS | ECS *target tracking* sobre SQS, KEDA en EKS | Worker pools de Cloud Run + CREMA (KEDA como servicio; escalador `prometheus`: el `gcp-pubsub` está obsoleto). El backlog solo está en Cloud Monitoring (1-3 min de retraso) |
| Pruebas de carga | Azure Load Testing (JMeter, Locust) | *Distributed Load Testing on AWS*, Locust en ECS | Locust en un Cloud Run job con `--processes` (sin servicio propio; sin red entre instancias) o en GKE Autopilot |
| Multi-agente gestionado | Foundry Agent Service (workflows, tool A2A) | AgentCore Runtime (protocolo A2A), Bedrock Agents (*multi-agent collaboration*) | Agent Runtime con A2A, multi-agente de ADK |
| Flujo durable con espera humana (9.G5, 9.P) | Durable Functions (`wait_for_external_event` contra `create_timer`), Logic Apps | Step Functions Standard (`.waitForTaskToken` + `TimeoutSeconds`; arranque con EventBridge Pipes) | Workflows (`await_callback` con `timeout`; arranque con Eventarc) |
| Cómputo | Functions, Container Apps, AKS | Lambda, ECS Fargate / App Runner, EKS | Cloud Run functions, Cloud Run, GKE |
| Base de datos | PostgreSQL Flexible Server | RDS / Aurora PostgreSQL | Cloud SQL para PostgreSQL, AlloyDB |
| Analítica | Fabric / Synapse | Redshift, Athena | BigQuery |
| Identidad | Entra ID, Managed Identity | IAM Roles, IAM Identity Center, Cognito (usuarios finales) | IAM + cuentas de servicio adjuntas, Identity Platform (usuarios finales) |
| Credenciales en local | `az login` | `aws sso login` + perfil | ADC de usuario + *impersonation* de una cuenta de servicio (sin claves JSON) |
| CI sin secretos | Federated credentials de Entra ID | OIDC → `AssumeRoleWithWebIdentity` | Workload Identity Federation (pool + proveedor OIDC de GitHub) |
| Secretos | Key Vault | Secrets Manager, KMS | Secret Manager, Cloud KMS |
| Delegación del usuario a una API (OBO, fase S) | Entra ID On-Behalf-Of | Token exchange de AgentCore Identity (RFC 8693) | `signJwt` de IAM con la cuenta del gateway |
| Configuración del entorno (14 A.11) | App Configuration (claves con etiqueta, *feature flags*, referencias a Key Vault; Free: 1 por suscripción) | Parameter Store o AppConfig (perfiles y despliegue gradual), referencias a Secrets Manager | Parameter Manager con referencias a Secret Manager |
| Coste real por recurso (14 A.9) | Cost Management (API de consultas, 8–24 h de retraso, cuota de `429` muy baja) | Cost Explorer, CUR | Billing reports, export a BigQuery |
| Red de seguridad de costes (14 A.9) | Barrido propio (Function App) por etiquetas y sondeo del presupuesto (`currentSpend`) | Budgets actions + EventBridge Scheduler y Lambda | Presupuesto → Pub/Sub → función |
| Observabilidad | Application Insights, Azure Monitor | CloudWatch, X-Ray (OpenTelemetry en ambos) | Cloud Monitoring, Logging y Trace (OpenTelemetry) |
| Trazas distribuidas | Application Insights (*transaction search*, mapa de aplicación) | X-Ray (Transaction Search sobre OTLP) | Cloud Trace por la Telemetry API (OTLP en `telemetry.googleapis.com`; logs enlazados con `logging.googleapis.com/trace`) |
| Logs centralizados | Log Analytics (KQL) | CloudWatch Logs (Logs Insights) | Cloud Logging (Log Analytics con SQL; sin tope diario: exclusiones) |
| Métricas y alertas | Azure Monitor Metrics, *log search alerts* + *action groups* | CloudWatch Metrics (EMF), *alarms* + SNS | Cloud Monitoring (una política por alerta PromQL, sin *recording rules*) + canales de notificación |
| Distribución de OpenTelemetry | Azure Monitor OpenTelemetry Distro, exporter `azuremonitor` | ADOT (AWS Distro for OpenTelemetry) | Google-Built OpenTelemetry Collector: `otlp_http` + `googleclientauth` (Telemetry API) y `googlemanagedprometheus` |
| Trazas de agentes gestionados | Foundry Tracing | AgentCore Observability | Trazas de Agent Runtime en Cloud Trace |
| Prometheus y Grafana gestionados | Managed Prometheus, Managed Grafana | Amazon Managed Prometheus, Amazon Managed Grafana | Managed Service for Prometheus (Grafana autogestionado) |
| Evals de RAG gestionadas (LLM-juez) | Foundry Evaluation (`GroundednessEvaluator`, `RelevanceEvaluator`, escala 1-5) | Bedrock Evaluations (RAG: *retrieve only* y *retrieve and generate*) | Gen AI Evaluation Service (`client.evals`, Preview): rúbrica `grounding` (0-1) y métricas LLM propias (`LLMMetric`) |
| Evals de agentes y LLM-juez | Foundry evaluators (`ToolCallAccuracy`, `IntentResolution`) | Bedrock evaluations (LLM-as-a-judge), AgentCore Evaluations | Gen AI Evaluation Service: trayectoria por cómputo (`evaluate_instances` de `v1beta1`, Preview; puntúa por conjunto, no por orden) y rúbricas `hallucination_v2` y `final_response_quality_v2` |
| Red teaming | AI Red Teaming Agent de Foundry (sobre PyRIT) | PyRIT o promptfoo contra Bedrock (sin servicio propio) | promptfoo con `vertex:` de atacante y juez, sin generación remota (sin servicio propio) |
| Prompts versionados (12.P) | *Prompt agents* versionados de Foundry (el Foundry nuevo no tiene registro de prompts; versión de Git en `metadata`) | Bedrock Prompt Management (borrador + `CreatePromptVersion`; versión de Git en metadatos) | Gestión de prompts de Agent Platform (`client.prompts`: cada prompt es un Vertex Dataset; sin etiquetas, la versión de Git va en el nombre de la versión) |
| Experimentos (12.P) | Azure ML: MLflow estándar con token de ARM, sin el plugin `azureml-mlflow` | MLflow App serverless de SageMaker (plugin `sagemaker-mlflow`, SigV4; `sagemaker:CallMlflowAppApi`) | Vertex AI Experiments (no habla MLflow: adaptador propio; sin *tags*) |
| Evaluación online gestionada (12.P5) | Evaluación continua de Foundry (evaluación de OpenAI Evals + regla `responseCompleted`; lee lo que guarda el Agent Service) | AgentCore Evaluations (configuración online sobre CloudWatch Logs y `aws/spans`; rol solo de Logs) | Online Monitors de Agent Platform (`onlineEvaluators`, Cloud Trace y Logging cada ~10 min; eventos `gen_ai.client.inference.operation.details`) |
| Drift | Azure ML data drift, alertas dinámicas de Azure Monitor | SageMaker Model Monitor, CloudWatch Anomaly Detection | Políticas PromQL de Cloud Monitoring sobre Managed Prometheus, generadas desde el dominio (11.G2) |
| IaC y CI/CD | Bicep, Azure DevOps | CloudFormation/CDK, CodePipeline | Infrastructure Manager (Terraform gestionado), Cloud Build / Cloud Deploy (Terraform y GitHub Actions en las tres) |
| Coste | Cost Management, presupuestos | Cost Explorer, AWS Budgets | Informes de Cloud Billing, presupuestos (ojo: miden neto de créditos por defecto) |

<a id="transversales"></a>

## Transversales: liderazgo técnico y stakeholders

1. **Tu experiencia es en Azure y Genaipocs está en AWS. ¿Por qué tú?** Los problemas difíciles de
   un sistema agéntico (calidad medible, seguridad, coste, operación) no dependen de la nube. He
   construido el mismo sistema en ambas, con la nube detrás de puertos y Terraform para las dos, así
   que sé qué cambia (servicios, IAM, límites) y qué no (arquitectura, evals, harness). Mi plan de
   las primeras semanas: aprender la plataforma interna y los límites de cuotas de Bedrock, no los
   conceptos.
2. **¿Qué caso de uso de IA abordarías primero en Genaipocs?** El de mayor valor con menor riesgo:
   el asistente interno de soporte (reembolsos, información de eventos). Tiene volumen, datos
   propios, un KPI claro (resolución sin humano, tiempo de gestión) y usuarios internos que toleran
   iterar. El asistente público llega después, con las evals y los guardrails ya probados.
3. **Un directivo pide "un agente que lo haga todo". ¿Qué respondes?** Que lo descompondría en
   agentes especializados con un triaje delante (fase 9), cada uno con su KPI y sus permisos
   mínimos. Propongo un primer alcance acotado con criterios de éxito acordados y lo amplío con datos.
   Un agente con todas las herramientas es más caro, más difícil de evaluar y más peligroso.
4. **¿Cómo mides el ROI de un agente de soporte?** Coste por conversación resuelta frente al coste
   de un ticket humano, tasa de resolución sin escalado, escalados correctos (no solo menos
   escalados), tiempo de respuesta y CSAT. Y el coste evitado de errores: un reembolso indebido o una
   promesa falsa también entran en la cuenta.
5. **¿Build o buy?** Comprar (gestionado) lo que no diferencia y da tiempo hasta el valor: RAG
   interno con Bedrock KB, ejecución de agentes con AgentCore. Construir lo que es el negocio o
   necesita control a escala: reglas de dominio, harness, evals y el retrieval del producto público.
   Siempre detrás de puertos, para poder cambiar de opinión.
6. **¿Cómo explicas a dirección que un LLM no es determinista?** Como un empleado nuevo muy rápido:
   necesita reglas, supervisión y evaluación continua. Lo traduzco a números: tasa de acierto en un
   dataset fijo, invariantes de seguridad a 0, coste por petición y un plan de contención (guardrails,
   aprobación humana, desactivación inmediata).
7. **¿Cómo llevas una PoC de IA a producción?** Con criterios de salida acordados antes de empezar:
   umbrales de evals, invariantes de seguridad, coste y latencia objetivo, observabilidad y un plan
   de despliegue gradual (interno → porcentaje de usuarios → todos) con vuelta atrás.
8. **¿Cómo lideras al equipo técnico?** Estándares que se comprueban solos (CI con calidad, evals y
   tests de ataque), decisiones escritas con su porqué (como los docs de fase), revisión de código
   centrada en riesgos y pairing en lo nuevo. Mi trabajo es que el equipo tome buenas decisiones sin
   mí, no tomarlas todas.
9. **Producto quiere una fecha que el equipo considera imposible. ¿Qué haces?** Hago visibles los
   trade-offs: alcance, fecha y calidad. Propongo qué entra en la fecha (un MVP con guardrails) y qué
   no, con el riesgo de cada opción. Lo que no negocio son la seguridad y las evals mínimas.
10. **RGPD y privacidad con proveedores de LLM.** Minimizar lo que se envía (las tools devuelven
    proyecciones, no el registro completo), redactar PII antes del proveedor y de las trazas,
    residencia de datos en la UE (perfiles `eu.` de Bedrock), acuerdos de tratamiento con el
    proveedor y auditoría de cada acción del agente.
11. **¿Cómo usas la IA en tu propio trabajo de desarrollo?** Como en este repo: instrucciones del
    proyecto versionadas (`AGENTS.md`), reglas por área, procedimientos como skills, verificación con
    los mismos comandos que la CI y revisión humana antes de cada commit. Con controles automáticos
    para lo que no puede fallar (el hook de términos prohibidos).

<a id="fase-0"></a>

## Fase 0 · Cimientos ([doc](fase-0-cimientos.md))

### Técnicas

1. **¿Por qué Clean Architecture en una PoC de IA?** Porque el LLM, la nube y el framework son lo
   que más cambia. Con puertos, cambiar Bedrock por Azure OpenAI o LangGraph por Strands es un
   adaptador nuevo, y los tests del dominio no se tocan.
2. **¿Dónde está la lógica de negocio en un sistema con agentes?** En el dominio, determinista y
   probado. El modelo extrae, clasifica y propone; el dominio decide (p. ej., `evaluate_refund`).
3. **¿Cómo pruebas sin gastar?** Adaptadores en memoria que implementan los mismos puertos; los
   tests de integración y los que tienen coste van aparte y se ejecutan de forma explícita.
4. **¿Por qué uv?** Resolución y sincronización muy rápidas, workspaces nativos y lockfile
   multiplataforma; `--locked` en CI garantiza builds reproducibles.
5. **¿Qué cambia al llevar el mismo sistema a GCP?** Tres cosas que no tienen equivalente directo.
   El *proyecto* es la unidad de facturación, cuotas e IAM, más fuerte que un grupo de recursos.
   Cada API se habilita por proyecto (`google_project_service`), y hay que añadirla al plan de
   infraestructura. Y la identidad va por cuentas de servicio que se suplantan, sin claves. Lo demás
   (dominio, puertos, evals, harness) no cambia: en la 0.G solo se añadieron configuración, IaC y
   un emulador.
6. **¿Cómo das acceso a GCP a la CI sin guardar claves?** Con Workload Identity Federation: GitHub
   emite un token OIDC por ejecución y STS lo cambia por uno temporal de una cuenta de servicio. Es
   el `AssumeRoleWithWebIdentity` de AWS. El matiz importante es la condición: en `identity.tf` uso
   los IDs numéricos del repositorio y del dueño (los nombres se pueden volver a registrar) y solo
   `refs/heads/main`, así que una PR con el workflow modificado no obtiene credenciales.
7. **Al añadir el SDK de una nube nueva el lock no resolvía. ¿Qué hiciste? (GCP)** `google-genai` iba
   por la 3.0 y ADK, el framework que lo envuelve, exigía `<3`. En un monorepo con varios
   frameworks manda el techo del framework, no la última versión del SDK. Por eso metí todas las
   dependencias de GCP en una subfase propia y temprana, con la suite completa, la CI y la imagen
   de agentes como prueba: descubrirlo cinco fases después cuesta mucho más.
8. **¿Cómo evitas que un proveedor nuevo "funcione" por accidente? (GCP)** Las raíces de composición
   eligen el adaptador con una cadena de `if` cuyo último caso era Bedrock. Al añadir `gcp` al enum,
   el sistema habría construido Bedrock sin avisar. Ahora un proveedor declarado sin adaptador
   lanza un error que dice en qué fase llega, y un test lo fija.

### Negocio y stakeholders

1. **Dirección quiere una demo de agente en dos semanas. ¿Por qué dedicar tiempo a arquitectura y
   CI?** Porque la demo que convence acaba en producción. Limito la inversión a lo que evita
   reescribirla: puertos, tests en memoria y CI (un par de días). A cambio, la demo puede cambiar de
   modelo o de nube sin rehacerse y cada mejora se verifica sola.
2. **¿Por qué datos sintéticos y no datos reales?** Por velocidad, reproducibilidad y RGPD: ninguna
   PII sale de producción para experimentar. La limitación es que son más "limpios" que la
   realidad; el plan es validar con una muestra anonimizada y aprobada por el DPO antes de producción.
3. **¿Cómo explicas Clean Architecture a un product manager?** Como enchufes estándar: el negocio
   es el aparato y los proveedores de IA o de nube son los enchufes. Cambiar de proveedor por precio
   o por calidad es cambiar el adaptador, no rehacer el producto.
4. **Producción está en AWS. ¿Para qué una tercera nube? (GCP)** No para operar en tres a la vez, que
   multiplica el coste operativo. Es *opcionalidad*: poder mover una pieza (por ejemplo, el
   proveedor de modelos) por precio, calidad o una caída regional. La prueba de que la arquitectura
   es portable es que la base para GCP cupo en cuatro subfases pequeñas, con coste 0 y las mismas
   evals. Esa prueba también da poder de negociación con el proveedor actual.
5. **Finanzas teme la factura de una cuenta nueva. ¿Qué controles pones el primer día? (GCP)** El
   presupuesto existe antes que cualquier recurso, con alertas al 50, 75 y 100 % y previsión al
   100 %. Mide el gasto *bruto*: por defecto GCP descuenta los créditos de prueba y las alertas no
   saltarían hasta agotarlos. Además, lo que se cobra por hora nace apagado (`*_enabled = false`) y
   se enciende solo en sesiones de trabajo.
6. **¿Cómo explicas la protección de `main` a alguien no técnico? (GCP)** Como la firma de dos personas
   en un pago: nada llega a la versión buena sin pasar por una revisión y por todas las
   comprobaciones automáticas (el check `release-gate`). Aplica también a quien administra el
   repositorio y a la IA que escribe código.

<a id="fase-1"></a>

## Fase 1 · SQL y `ticketing_api` ([doc](fase-1-sql.md))

### Técnicas

1. **¿Cómo evitas la sobreventa con miles de compradores a la vez?** Un `UPDATE ... WHERE available
   >= :q RETURNING` atómico, más un `CHECK` en la tabla. Nada de leer y escribir en dos pasos: el
   test de integración demuestra que pierde actualizaciones.
2. **¿Optimista o pesimista?** Pesimista cuando la contención es alta o la decisión lee varias filas
   (reembolsos); optimista (versión) cuando los conflictos son raros. Aquí, además, la sentencia
   condicional evita bloquear en la compra.
3. **¿Cómo haces idempotente un `POST`?** `Idempotency-Key` con índice único: misma clave y mismo
   cuerpo ⇒ misma respuesta; distinto cuerpo ⇒ `409`.
4. **¿Por qué `CONCURRENTLY`?** Un `CREATE INDEX` normal bloquea las escrituras de la tabla durante
   toda la creación. Coste: no va en transacción y puede quedar `INVALID`.
5. **Una consulta no mejora con índices, ¿qué haces?** Si es analítica (recorre todo), sacarla del
   OLTP: réplica de lectura de Aurora, vista materializada o warehouse (Redshift/Athena).
6. **¿Qué cambia en la capa SQL al pasar a GCP?** Nada del código: esquema, migraciones,
   bloqueos e idempotencia son PostgreSQL estándar; cambia la cadena de conexión. En GCP elegiría
   Cloud SQL para PostgreSQL (o AlloyDB si hay mezcla analítica, por su motor columnar) con
   autenticación IAM, el equivalente de IAM database authentication en Aurora y de Entra ID en
   Flexible Server. Se despliega en la fase 15.

### Negocio y stakeholders

1. **Sale a la venta un evento muy popular y producto pide "que no se caiga y no vendamos de
   más". ¿Qué les prometes?** Sobreventa cero garantizada por la base de datos, no por el código.
   El riesgo es la contención en la fila de la sesión: si el pico lo exige, cola virtual o reparto
   del inventario en varias filas. Lo mediría con p95 de compra, tasa de `409` y conversión.
2. **¿Por qué un proyecto de agentes empieza por una API transaccional?** Porque los agentes
   reintentan y se equivocan: sin idempotencia ni bloqueos, un reintento es un cobro o un reembolso
   doble. Eso cuesta dinero y confianza, y ningún prompt lo arregla.
3. **Finanzas quiere ingresos por ciudad en tiempo real sobre producción.** Les enseño el dato: esa
   consulta tarda ~640 ms y recorre los 3 M de pedidos con o sin índices, compitiendo con las
   compras. Negocio con ellos la frescura real que necesitan y la sirvo desde una réplica o un
   warehouse.
4. **Finanzas quiere los ingresos por ciudad y en GCP está BigQuery. ¿Lo usas?** Sí,
   pero fuera del camino transaccional: la consulta de ~640 ms sobre 3 M de pedidos va a BigQuery
   (consultas federadas a Cloud SQL o una réplica), como iría a Redshift o Athena en AWS. Así las
   compras no compiten con los informes.

<a id="fase-2"></a>

## Fase 2 · Capa de modelos y LLM gateway ([doc](fase-2-modelos.md))

### Técnicas

1. **¿Por qué un LLM gateway?** Para centralizar lo transversal (cuotas, fallback, routing, trazas,
   coste, seguridad) fuera del código de negocio y cambiar de proveedor sin tocar casos de uso.
2. **¿Cómo bajas el coste sin perder calidad?** Routing al modelo más barato capaz, prompt caching
   con prefijos estables, salidas estructuradas cortas y medir el coste por petición.
3. **Prompt caching en Bedrock frente a Azure.** Bedrock: explícito con `cachePoint` al final del
   prefijo estable; en Claude la escritura cuesta un 25 % más y la lectura un 90 % menos. Azure:
   automático para prefijos ≥ 1024 tokens, sin coste de escritura. Medido en Azure con un manual de
   ~9 K tokens: el 98 % del prompt sale de caché desde la segunda llamada, el coste baja un 58 % y
   la latencia p50 un 27 % en `gpt-4.1-mini`.
4. **¿Qué haces ante un 429?** No reintentar contra el mismo despliegue: limitar en cliente (token
   bucket por TPM) y saltar a otro proveedor o región. En AWS, perfiles de inferencia entre regiones
   y, si el volumen es estable, throughput aprovisionado; en Azure, APIM con backends balanceados.
   Y revisar la capacidad: me pasó con 50 K TPM y prompts de 10 K tokens (5 peticiones por minuto).
   La capacidad de un despliegue Standard no se paga, así que se dimensiona según la carga y el
   límite en cliente se deja por debajo, con margen.
5. **¿LiteLLM o gateway propio?** LiteLLM da rapidez y cobertura de proveedores; el propio da control
   y tests deterministas. Aquí conviven tras el mismo puerto y, medidos con los mismos 20 emails,
   dan la misma calidad (20/20), el mismo enrutado y el mismo coste: se elige por control y operación.
6. **¿Qué tuviste que cambiar en el puerto para añadir Gemini?** Un campo: `ToolCall.signature`.
   Gemini 3 y 4 devuelven una *thought signature*, un estado opaco de su razonamiento, en la
   primera llamada a tool de cada paso, y si no se la devuelves en el turno siguiente responde 400.
   El SDK lo hace solo si reenvías sus objetos, pero nuestro historial es neutro (`ChatMessage`),
   así que la firma tiene que viajar en él: es lo único que sobrevive a reintentos, fallback y
   checkpoints. Va en base64 para que el historial siga siendo JSON.
7. **¿Qué pasa si el gateway salta a Gemini a mitad de una conversación que empezó en Azure?** Las
   llamadas de Azure no tienen firma y Gemini daría 400. Google documenta un valor ficticio
   (`skip_thought_signature_validator`) para ese caso, que el adaptador pone solo en la primera
   llamada de cada paso (duplicarla también da 400). Es un "último recurso" que degrada algo el
   razonamiento, pero mantiene vivo el fallback, que es lo que importa en una caída.
8. **¿Cómo encadenas tres nubes en el fallback y qué cambia entre tu gateway y LiteLLM? (GCP)** Una
   lista ordenada (`LLM_GATEWAY__FALLBACK_PROVIDERS=aws,gcp`). Cada eslabón tiene su propio
   breaker y su cuota. Un 429 salta al siguiente sin reintentar; un 5xx se reintenta con backoff y
   después salta. En LiteLLM es la misma cadena declarada como *fallbacks* del Router. La
   diferencia que encontré fue la firma de Gemini: LiteLLM la mete dentro del id de la llamada para
   clientes OpenAI, y un id de 100 caracteres en base64 rompe el salto a Bedrock, que solo acepta
   `[a-zA-Z0-9_-]`. Por eso el adaptador la saca a `ToolCall.signature`, igual que en el carril B.
9. **Caché implícita o explícita en Gemini: ¿cuál eliges?** La implícita es gratis pero no está
   garantizada. La explícita (`CachedContent`) garantiza el 90 % de descuento a cambio de pagar
   la escritura y el almacenamiento por hora, y congela sistema y tools (no pueden ir en la
   petición). Con un manual de 9 K tokens en Flash-Lite, la explícita compensa a partir de unas 5
   peticiones por hora con el mismo prefijo. Además, Gemini 4 no la admite: el adaptador degrada
   a la implícita en vez de fallar, porque una optimización de coste nunca debe tumbar una
   petición.
10. **¿Por qué el adaptador de Gemini ignora la temperatura?** Porque los modelos actuales (3.5+ y
   Gemini 4) la ignoran y Google anuncia que la rechazará. Lo comprobé en la documentación antes de
   escribir el adaptador: el plan, de hace una semana, todavía nombraba modelos que ya eran
   *legacy*. Lo que se controla es `thinking_level`, por tier, porque el razonamiento se factura
   como salida: Hydrogen piensa en `high` por defecto y eso multiplica coste y latencia.
11. **¿Usarías el router gestionado de la nube en lugar de tu routing?** Lo trataría como un
   modelo más detrás del gateway (`LLM_GATEWAY__ROUTER=managed`), con dos condiciones: la regla de
   dominio va delante (un turno con tools de escritura va siempre al potente propio, porque ningún
   router sabe que `request_refund` tiene efectos) y su tarifa entra en el coste por petición. En
   AWS, Bedrock Intelligent Prompt Routing solo enruta entre dos modelos de una familia (Nova Lite
   y Pro en la UE; sin Claude); en Azure, el Foundry model router elige entre hasta 45 modelos con
   modo y subconjunto; en GCP, Model Optimizer sigue experimental.
12. **¿Cómo sabes qué modelo eligió el router y cuánto costó?** Cada nube lo dice en la respuesta:
   Azure en `model`, Bedrock en `trace.promptRouter.invokedModelId` (el ARN del perfil de
   inferencia) y Gemini en `model_version`. El adaptador lo pone en `LLMResponse.model`, así que
   `PriceTable` aplica el precio del modelo real y `routed_cost` suma la tarifa: por token de
   entrada en Azure (0,154 $/M en Data Zone) y por petición en AWS (0,001 $).

### Negocio y stakeholders

1. **¿Cuánto costará el asistente de soporte al mes?** Lo estimo con una fórmula y no con una
   intuición: conversaciones × llamadas por conversación × tokens × precio. Orden de magnitud con
   precios orientativos de `gpt-4.1-mini`: 100 000 conversaciones con 4 llamadas de 3 000 tokens de
   entrada y 300 de salida salen por unos 670 $/mes; con el prefijo cacheado y routing al modelo
   barato baja a la mitad o menos. El gateway mide el coste real por petición desde el primer día.
2. **¿Qué riesgo tiene depender de un proveedor de modelos?** Caídas, cuotas, cambios de precio y
   retirada de modelos. Lo mitigo con el gateway (fallback entre proveedores por configuración),
   evals que permiten validar un modelo nuevo en horas y precios en una tabla versionada.
3. **¿Por qué no usar siempre el mejor modelo?** Porque la mayoría de peticiones (clasificar,
   extraer, FAQ) no lo necesitan y el modelo grande multiplica coste y latencia. El routing envía
   lo difícil al potente y las evals confirman que la calidad no baja. En el triaje de soporte, 18
   de 20 emails fueron al modelo barato con un 100 % de acierto. Y un router "inteligente" con otro
   LLM tomó las mismas decisiones a un 42 % más de coste: lo sencillo ganó, y lo demuestro con datos.
4. **Google duplica los precios de dos modelos en las próximas semanas. ¿Qué haces?** Es el riesgo
   de proveedor que justifica el gateway: los precios viven en una tabla versionada (ya con las
   subidas), el coste se mide por petición y cambiar de modelo es configuración, no un proyecto.
   Antes de cambiar, las evals de la fase 5 dicen si el modelo alternativo mantiene la calidad, así
   que la decisión se toma con datos de coste y calidad, no por miedo a la factura.
5. **Dirección pregunta: ¿tres proveedores de modelos no es complicarse? (GCP)** El código de negocio
   solo conoce un puerto, así que el tercer proveedor ha sido un adaptador más (tres subfases sin
   tocar casos de uso). A cambio, el asistente de Genaipocs sigue respondiendo si una nube se cae o
   agota su cuota, y negociamos precios con alternativas reales. Lo que sí cuesta es operarlo:
   tres cuotas, tres facturas y evals que validen cada modelo. Por eso en producción dejaría AWS
   como principal y las otras dos como respaldo, no reparto de tráfico.
6. **¿Cómo explicas la caché de prompts a Finanzas? (GCP)** Como un descuento por repetir: el manual de
   políticas que acompaña a cada pregunta se cobra entero la primera vez y un 90 % más barato las
   siguientes. En una nube el descuento es automático pero no garantizado; en otra lo garantizas
   pagando un pequeño "alquiler" por hora. Decidimos con el benchmark, por volumen: con tráfico
   continuo, el descuento automático basta.
7. **Un proveedor ofrece un router que "ahorra hasta un 30 %". ¿Lo activamos?** Primero hago
   la cuenta con nuestro tráfico. En AWS, el router cobra 1 $ por cada 1000 peticiones: en un
   triaje corto eso es 18 veces lo que cuesta Nova Lite, y solo compensa frente a "siempre el modelo
   grande" con prompts de más de ~950 tokens. Nuestro routing ya manda el 90 % al modelo barato
   gratis, así que el router solo aportaría si acierta donde la heurística falla. Lo decide la demo
   con los mismos 20 emails (`--router heuristic managed`), no la nota de prensa.
8. **¿Cómo le explicas a dirección el router gestionado?** Como una centralita que decide qué
   especialista atiende cada llamada: cómoda, pero cobra por cada llamada que pasa y solo conoce a
   los especialistas de su casa. Nos interesa si el catálogo crece tanto que no queremos mantener
   las reglas a mano; mientras sean dos modelos, nuestras reglas son gratis y auditables.

<a id="fase-3"></a>

## Fase 3 · Indexación event-driven ([doc](fase-3-comparativa.md))

### Técnicas

1. **¿Cómo haces la ingesta idempotente y sin huecos?** Hash de contenido en un ledger: un documento
   sin cambios no se vuelve a embeber. Al actualizar, primero upsert de los chunks nuevos y después
   borrado de los obsoletos, así una consulta nunca ve el documento vacío (LlamaIndex, por defecto,
   borra antes de insertar).
2. **¿Qué pasa con un documento que siempre falla?** Tras N entregas va a la cola de mensajes
   fallidos (DLQ) para revisarlo, sin bloquear al resto. Un test de integración destapó que en
   RabbitMQ 4.3 `nack(requeue)` ya no cuenta para el límite (bucle infinito); se resolvió con `reject`.
3. **¿Bedrock Knowledge Bases o pipeline propio?** Bedrock KB para llegar rápido y sin operar
   servidores (conocimiento interno). Pipeline propio cuando hace falta control del troceo, los
   metadatos y el coste a escala (producto público). Mismo corpus y misma cola en los tres carriles.
4. **¿Por qué S3 Vectors y no OpenSearch Serverless?** S3 Vectors no tiene capacidad mínima
   reservada: se paga almacenamiento y consultas. A cambio no tiene BM25 nativo, y la búsqueda
   híbrida necesita OpenSearch o un BM25 aparte.
5. **¿Qué estrategia de chunking?** Por frases y sin títulos huérfanos (el chunker inicial dejaba
   un 29 % de cortes en guías largas; ahora un 0 %). La elección final se decide con evals de
   retrieval (fase 5), no a ojo.
6. **¿Cómo sabes que la ingesta incremental funciona en producción?** Midiéndola: en Azure,
   republicar los 116 documentos generó **0** llamadas de embeddings (hash en el ledger) y cambiar
   uno generó **1**. En el carril gestionado, el indexer reprocesaba todo en cada ejecución y
   la causa no era el servicio sino nuestro script: resubía todos los blobs y eso cambia su
   fecha de modificación. Con una comprobación de MD5 antes de subir, 0 cambios = 0 procesados.
   Lección: "gestionado" no te quita la responsabilidad de la idempotencia.
7. **¿Qué cambia al llevar tu cola de SQS a Pub/Sub?** Que Pub/Sub separa el tema (donde se
   publica) de la suscripción (donde viven los mensajes): los workers comparten una suscripción
   para repartirse el trabajo, y publicar en un tema sin suscripciones pierde el mensaje. Por eso
   la DLQ es un tema **con su propia suscripción**. El reintento es un *nack* y el backoff lo pone
   la `retry_policy` de la suscripción; el error permanente se publica a mano en la DLQ, como en
   SQS. El mismo test de contrato que pasan RabbitMQ, SQS y Service Bus lo pasa Pub/Sub contra el
   emulador (5 de 5), con una diferencia: Pub/Sub exige un mínimo de 5 entregas antes de la DLQ.
8. **¿Qué permiso se olvida casi todo el mundo con la DLQ de Pub/Sub?** El del agente de servicio
   de Pub/Sub: tiene que poder publicar en el tema DLQ y suscribirse a la suscripción original. Sin
   eso, la dead-letter policy aparece configurada pero no mueve nada y el mensaje se reintenta
   para siempre. En `pubsub.tf` va explícito, junto con los permisos por recurso de la app.
9. **¿Por qué Agent Retrieval y no Vector Search en GCP?** Porque Vector Search 2.0 salió GA en
   marzo de 2026 con otro nombre (Agent Retrieval) y otro modelo: *collections* que guardan el
   objeto JSON con su vector, filtros tipo `$eq` y pago por uso, mucho más cerca de S3 Vectors.
   Vector Search 1.0 obliga a desplegar un endpoint con VMs por horas aunque nadie consulte. Lo vi
   en la verificación previa, no en el plan, que tenía una semana: por eso cada fase empieza
   comprobando la documentación. Al adaptarlo aparecieron tres bordes que el puerto oculta: IDs
   RFC1035 (hash determinista), ausencia de *upsert* (crear o reemplazar) y números que vuelven
   como `float` (metadatos también en JSON).
10. **Gemini pide `task_type` en los embeddings: ¿qué cambia?** El vector de un documento y el de
   una consulta se optimizan distinto (`RETRIEVAL_DOCUMENT` frente a `RETRIEVAL_QUERY`), algo que
   ni Azure OpenAI ni Titan hacen. El puerto ya separaba `embed_texts` de `embed_query`, así que
   encajó sin tocarlo. Además, recorto a 1024 dimensiones (Matryoshka) para usar el mismo esquema
   en las tres nubes y normalizo yo, porque Google solo garantiza la norma a 3072.
11. **¿Cómo garantizas la ACL en RAG Engine si su filtro por metadatos está en preview?** No me
   apoyo en él: un corpus por nivel de acceso (`public` e `internal`) y la ACL se aplica eligiendo a
   qué corpus se pregunta. Es separación física de datos en lugar de un filtro que, si falla en
   silencio, enseña el manual interno a un cliente. El coste es la poda: si un documento pasa de
   público a interno, primero se importa en el corpus nuevo y después se borra del viejo. Es la
   misma regla que en todo el repo: una función en preview nunca va en el camino de la seguridad.
12. **¿Qué es el *claim-check* y por qué el mensaje de indexación ya no lleva el texto?** El mensaje
   lleva la ruta del objeto (`source_uri`, p. ej. `s3://bucket/policy/refunds.pdf`) y el worker lo
   descarga. Las colas tienen límites de tamaño (1 MiB en SQS, 256 KB en Service Bus Standard) y un PDF
   grande no cabe; además, el bucket
   pasa a ser la fuente de verdad. El riesgo es el *confused deputy*: un mensaje que apunte a otro
   bucket haría leer al worker lo que no debe. Por eso cada origen solo acepta su bucket y la ruta
   debe seguir la convención `<doc_type>/<id>.<ext>`; lo demás va a la DLQ.
13. **¿Cómo comparas tres parsers gestionados que devuelven formatos distintos?** Normalizando: cada
   adaptador lleva su salida (el Markdown con tablas HTML de Document Intelligence, el
   `standardOutput` de Bedrock Data Automation, el árbol de bloques del Layout Parser) al mismo
   Markdown, y un test de paridad exige la misma tabla en las tres nubes. En AWS uso la API
   **síncrona** de BDA, con los bytes en línea y sin bucket intermedio; para documentos grandes
   haría falta la asíncrona por S3. Y una caché por sha256 del fichero evita pagar dos veces el
   mismo parseo, porque el ledger solo deduplica después de parsear.
14. **Si el bucket avisa de cada subida y cada borrado, ¿qué haces cuando los avisos llegan
   desordenados o repetidos?** No confío en el tipo de aviso: lo traduzco a una acción `sync` que
   solo dice dónde mirar. El worker comprueba el objeto: si existe, lo indexa (y el ledger evita
   el trabajo si no ha cambiado); si no, lo retira. En AWS el camino es S3 → EventBridge → SQS; en
   Azure, Event Grid → Service Bus; en GCP, una notificación de Cloud Storage a Pub/Sub, no
   Eventarc, que entrega por *push* y mi worker consume por *pull*. Lo probé de punta a punta en
   el AWS Emulator.
15. **¿Cuándo eliges un log tipo Kafka en vez de una cola?** Cuando necesitas **releer**. En una cola
   (SQS, Service Bus) el mensaje desaparece al confirmarlo; en un log (MSK, Event Hubs, Managed
   Kafka) se queda los días de retención y cada grupo de consumidores lleva su offset. Con un
   grupo nuevo, `indexer.replay` reconstruye un índice con otro modelo de embeddings sin pedir a
   nadie que republique. A cambio, lo que la cola da gratis lo pone el cliente: commit después del
   handler, reintentos y la DLQ como otro tema. La clave de partición `document_id` además da orden
   por documento.
16. **¿Cómo te conectas a MSK, Event Hubs y Managed Kafka sin guardar claves?** Con SASL
   OAUTHBEARER y un *callback* que pide un token a la identidad del proceso al conectar y antes de
   que caduque: en AWS, el firmador oficial de MSK IAM (puerto 9098); en Azure, Entra ID con el
   ámbito del namespace (9093); en GCP, el token de Google envuelto en el formato que espera Managed
   Kafka. Un hallazgo de AWS: MSK **Serverless** no tiene API de temas (`CreateTopic` es solo de
   clústeres provisionados), así que los temas se crean con un script idempotente con AdminClient
   desde la VPC.

### Negocio y stakeholders

1. **¿Qué recomiendas a Genaipocs y por qué dos respuestas?** Conocimiento interno: Bedrock KB, por
   tiempo hasta el valor y cero operación; el lock-in es aceptable. Producto público: pipeline
   propio sobre SQS, por control, coste predecible y portabilidad. Y un carril de framework como
   laboratorio para probar estrategias antes de llevarlas a producción.
2. **¿Cuánto cuesta indexar el conocimiento?** Los embeddings cuestan céntimos para este corpus (del
   orden de 10⁵ tokens). Lo caro es la capacidad fija (un AI Search Basic ronda los 70 €/mes) y las
   reindexaciones completas al cambiar de modelo o de troceo: por eso se versiona el pipeline.
3. **Operaciones cambia una política y quiere que el asistente la sepa ya.** La ingesta es por
   eventos: publicar el documento encola su indexación. Acordaría un objetivo de frescura (p. ej.,
   minutos) y lo mediría como latencia de ingesta, con alertas sobre la DLQ.
4. **¿Te cuesta algo tener la ingesta preparada para una tercera nube? (GCP)** En código, un adaptador
   de unas 300 líneas y una línea en la factoría: el caso de uso, el ledger y los tests no
   cambian. En la nube, Pub/Sub cuesta 0 a este volumen (10 GiB al mes gratis). El valor para
   Genaipocs es poder negociar con los proveedores y mover cargas sin reescribir la ingesta.
5. **Dirección pregunta si el RAG gestionado de GCP sale más barato que el de AWS.** Depende del
   uso, no del precio por consulta. Bedrock KB sobre S3 Vectors no tiene coste fijo; RAG Engine en
   su nivel Basic levanta un Spanner que se paga por horas aunque nadie pregunte, y AI Search Basic
   ronda los 70 €/mes. Para conocimiento interno con poco tráfico, AWS; para un asistente con uso
   continuado, el coste fijo se diluye y decide la calidad medida con el golden dataset (fase 5).
   Por eso en desarrollo el carril A de GCP es efímero: se enciende para validar y se apaga.
6. **Operaciones sube PDFs con tablas de comisiones y el asistente responde mal: ¿qué propones y
   cuánto cuesta?** Un parser gestionado con layout antes del troceo (Bedrock Data Automation en
   AWS, Document Intelligence en Azure) y un troceo que no separe las filas de su cabecera: era
   justo el fallo que encontré. Cuesta del orden de 10 $ por 1.000 páginas, y la caché por hash
   hace que cada fichero se pague una sola vez. El KPI es la precisión del retrieval en preguntas
   sobre tablas, medida con el golden dataset antes y después.
7. **Dirección pregunta si hace falta Kafka "porque es el estándar".** Para la ingesta de
   conocimiento, no por defecto: la cola cuesta céntimos y el pipeline ya es idempotente. Kafka
   compensa si queremos reindexar desde el histórico sin depender de los equipos que publican, o
   si el mismo flujo de eventos lo consumen varios equipos. El precio importa: Event Hubs Standard
   ronda los 22 $ al mes y MSK Serverless unos 0,75 $ por hora (~550 $ al mes) aunque no haya
   tráfico. Lo dejé implementado y apagado, con el mismo contrato que las colas: cambiar es una
   variable, no una reescritura.

<a id="fase-4"></a>

## Fase 4 · Retrieval avanzado ([doc](fase-4-retrieval.md))

### Técnicas

1. **¿Por qué RRF y no sumar scores?** BM25 y coseno tienen escalas distintas. RRF combina
   posiciones y evita calibrarlas; el recall sigue dependiendo de la ventana de candidatos. Y
   no es gratis: medido en Azure con 144 preguntas, la híbrida RRF rindió **peor** que el vector
   solo (recall@5 0,79 frente a 0,95), porque la parte léxica diluía el orden. Con el Semantic
   Ranker encima fue la mejor (0,97). La híbrida se valida con datos; no se asume.
2. **¿Dónde se aplica la ACL?** Antes del ranking y del top-k, en el backend, y de nuevo en la
   aplicación. El LLM no puede ampliar el alcance ni generar la ACL como filtro.
3. **¿HyDE no introduce alucinaciones?** Su texto es hipotético y solo guía la búsqueda; la
   respuesta usa exclusivamente fuentes reales recuperadas. Puede empeorar el recall, así que se
   mide frente a la híbrida sin HyDE.
4. **¿Una respuesta con citas es fiable?** Las citas demuestran trazabilidad, no que la afirmación
   se deduzca de la fuente. Aquí se reduce el riesgo con extracción literal, y aun así hay que
   evaluar relevancia, vigencia y suficiencia de la evidencia.
5. **¿Por qué embeddings `hashing` en local?** Permiten tests deterministas sin red, coste ni
   modelos locales. No demuestran recuperación semántica: eso requiere embeddings reales y evals.
6. **¿Parent-child y auto-merging son lo mismo?** No. La expansión explícita siempre devuelve el
   padre de un acierto; auto-merging solo sube al padre si se recupera una proporción suficiente de
   hijos. El umbral y el tamaño del padre se evalúan.
7. **¿Qué aporta LlamaIndex si ya tienes puertos?** Compone retrievers y docstores existentes sin
   mover seguridad ni reglas de negocio al framework. El coste: adaptar contratos, conocer sus
   valores por defecto y asumir cambios de API.
8. **¿Bedrock Rerank equivale al Semantic Ranker de Azure?** Ambos reordenan, pero Bedrock Rerank
   acepta candidatos de nuestra aplicación y el Semantic Ranker trabaja sobre los primeros
   resultados de su propio índice. No comparten escalas de score.
9. **¿Qué garantiza una cita de un servicio gestionado (Bedrock KB, Foundry IQ)?** Que el fragmento
   existe y apunta a una referencia autorizada devuelta por la knowledge base. No que la afirmación
   sea fiel a la fuente: eso lo miden las evals.
10. **¿Cómo aseguras la ACL si es el agente quien decide la llamada?** En el servidor, no en el
    prompt: una knowledge source por audiencia con filtro base y el agente vinculado a ella. El
    adaptador rechaza filtros que no puede garantizar. Para ACL por usuario, permisos de identidad
    en el índice y el token del usuario.
11. **¿Cómo evitas activar la nube sin querer?** Composición explícita: cada pieza cloud es una
    variable con valor local por defecto, las combinaciones incoherentes fallan al arrancar y
    `/health` declara qué está activo. Falta de configuración = error, no fallback silencioso.
12. **¿Usarías reescritura de consultas, HyDE o filtros inferidos por LLM?** Solo si lo demuestran
    las evals. En Azure, con el golden dataset, ninguna mejoró a la híbrida + Semantic Ranker y
    todas triplicaron la latencia (de ~220 ms a 700–1.200 ms). Y la primera medición fue
    engañosa: los fallos venían del esquema (permitía varias consultas y texto libre en los
    filtros), no de la técnica. Lo arreglé haciendo imposible el error en el esquema y volví a
    medir antes de decidir.
13. **¿Cómo haces búsqueda híbrida en Agent Retrieval? (GCP)** Con `batch_search_data_objects`: una
   búsqueda vectorial y una de texto completo en la misma petición, fusionadas en el servidor con
   RRF (`Ranker(rrf)`), como la híbrida de AI Search. La ACL viaja como filtro JSON en cada
   búsqueda (`{"acl": {"$in": [...]}}` dentro de un `$and`, porque el filtro admite dos niveles
   de anidación) y se vuelve a comprobar en cada resultado: uno fuera del alcance es un error, no
   algo que se descarta. Incluso BM25 solo pasa por el batch, para que el score sea siempre el
   documentado del ranker.
14. **Agent Retrieval trae un reranker integrado. ¿Por qué no es tu reranker por defecto? (GCP)** Porque
   la documentación dice que, si el ranking falla, el batch devuelve el RRF **sin avisar**. Medirías
   un sistema y estarías sirviendo otro. En Azure pedimos lo contrario (`semantic_error_mode=fail`).
   Por defecto uso la Ranking API como `RerankerPort`, que falla de forma explícita, y el
   integrado queda como motor de la comparativa hasta comprobar en la nube cómo se comporta.
15. **¿Qué ve la Ranking API de tus datos? (GCP)** Solo el título y el texto de candidatos que la app ya
   autorizó, con su posición como id. Pido la respuesta sin detalles y aplico el orden sobre mis
   registros originales: el servicio no puede cambiar un texto ni colar un documento. Un id
   desconocido, repetido o un score no finito es un error, igual que con Bedrock Rerank.
16. **¿Qué tiene de especial validar las citas de Gemini con RAG Engine?** Tres cosas. Los
   offsets de cada segmento van en **bytes UTF-8**: si cortas el texto en Python con ellos, la
   cita se desplaza en cuanto hay una tilde, y en un marketplace en español la hay en casi todas
   las frases. Cada petición admite **un solo corpus**: con la ACL partida en corpus, un usuario
   interno exige dos consultas y fusionarlas por posición, porque las distancias de almacenes
   distintos no se comparan. Y todo el texto no blanco debe estar cubierto por un segmento: lo
   que el modelo diga sin fuente invalida la respuesta, como en Bedrock.
17. **GCP tiene dos RAG gestionados, RAG Engine y Agent Search. ¿En qué se diferencian para tu
   ACL?** En RAG Engine el filtro por metadatos está en preview, así que separé los datos en un
   corpus por nivel de acceso; en Agent Search el filtro sobre `structData` es GA y lo uso como
   en AI Search, comprobando además cada fragmento por su ruta. La regla es la misma en las tres
   nubes: la seguridad no se apoya en una función en preview y todo lo que devuelve el servicio
   se vuelve a comprobar. Y un detalle que solo se ve leyendo el SDK: el troceo de Agent Search
   no admite Markdown, así que el corpus se sube como HTML.
18. **¿Por qué buscar en Aurora con pgvector y no en un buscador aparte como OpenSearch o AI
   Search?** Si los datos ya viven en PostgreSQL, la búsqueda léxica (`tsvector`), la vectorial
   (HNSW) y la híbrida (RRF) caben en **una consulta SQL** con la ACL en el mismo `WHERE`: un
   sistema menos que pagar, asegurar y mantener sincronizado. `PgRetrieval` es el mismo código en
   Aurora, Flexible Server (DiskANN) y AlloyDB (ScaNN), y cubrió un hueco: AWS no tenía carril B
   en el servicio. Se pierde el ranker integrado (queda `RerankerPort`); en local, la híbrida de PostgreSQL
   fue la mejor (MRR 0,981 frente a 0,953 en memoria).
19. **¿`ts_rank_cd` de PostgreSQL es BM25?** No: puntúa por densidad de cobertura (lo cerca que
   aparecen los términos) y no pondera por IDF. En la 4.P6 falló dos preguntas sobre «Los Angeles»
   en español: el diccionario inglés conservaba «los» y premiaba los eventos con las dos palabras
   seguidas sobre la FAQ. La híbrida lo compensa porque el vector sube la FAQ. Cosmos DB sí hace
   BM25 (`FullTextScore`), igual que AI Search y OpenSearch.
20. **¿Cómo se conecta el servicio a Aurora sin contraseña, y en Azure y GCP?** Con un token de
   IAM de RDS como contraseña de cada conexión nueva (asyncpg acepta una función asíncrona como
   `password`) y TLS obligatorio; el usuario necesita el rol `rds_iam`. En Flexible Server es un
   token de Entra ID y en AlloyDB un token OAuth de IAM con el correo como usuario. El token solo
   sirve para entrar: la conexión abierta sigue viva aunque caduque, y un pool que retiene
   conexiones ociosas impide que Aurora serverless se pause a 0 ACU.
21. **¿Qué haces si el emulador no soporta lo que usas en producción? (Azure)** El emulador vNext
   de Cosmos DB no tiene full-text ni RRF, y su DiskANN filtra después del `TOP` (perdía
   resultados con un filtro). En local, `bm25` e `hybrid` devuelven un error explícito (503 con el
   motivo) en lugar de caer a vector, y el vector se pide con distancia exacta; lo que falta se
   prueba con dobles y en la nube, con las mismas evals. Nunca una degradación silenciosa: daría
   métricas de un sistema distinto del que se despliega.
22. **¿Por qué el contrato del contenedor de Cosmos DB vive en Python y no en Terraform?** Porque
   el código depende de él (partición `/document_id`, un campo de texto por idioma, política
   vectorial). `container_definition` genera `cosmos_container.json`, Terraform lo aplica con
   `azapi` (azurerm no modela esas políticas) y un test comprueba que coinciden. La política
   vectorial es inmutable: cambiarla obliga a recrear el contenedor y reindexar.

### Negocio y stakeholders

1. **Soporte dice que el asistente "se inventa cosas". ¿Qué haces?** Primero medir: qué preguntas,
   con qué frecuencia y por qué (el documento no se recuperó o el modelo no lo usó). Después, citas
   obligatorias, abstención cuando no hay evidencia y un dataset fijo para comprobar la mejora. El
   KPI es la tasa de respuestas con cita válida y la de abstenciones correctas.
2. **¿Por qué es mejor "no lo sé" que una respuesta?** Porque una política de reembolso inventada
   cuesta dinero, reclamaciones y confianza. Un "no lo sé" bien gestionado escala a una persona; es
   un coste conocido y acotado. En la prueba con el agente gestionado de Azure: 10/10 respuestas
   con la cita correcta y 4/5 abstenciones; la quinta respondió con una política cercana que no
   contestaba a lo preguntado. Por eso, además de exigir citas, hace falta un juez de fidelidad.
3. **Un proveedor retira el servicio en el que te apoyabas. ¿Cómo lo gestionas?** Como con *On Your
   Data*, retirado el 14-10-2026: comprobar el ciclo de vida antes de diseñar, documentar la
   decisión y su alternativa (Foundry Agent Service + Foundry IQ) y, gracias a los puertos, cambiar
   un adaptador en lugar del producto.
4. **¿Cómo valida un equipo que un servicio gestionado hace lo que promete?** Con el mismo dataset
   y las mismas métricas que el resto, en la nube y no solo con simulaciones. En la primera
   validación real del carril gestionado aparecieron seis fallos que los tests locales no podían
   ver (versión de API, valores por defecto, formato de citas). Cada uno quedó con su test de
   regresión basado en la respuesta real capturada.
5. **¿Cuánto cuesta añadir el reranker de GCP y cuándo lo pagarías?** Por uso: del orden de 1 $
   por 1000 consultas y sin recurso fijo, como Bedrock Rerank; el Semantic Ranker de Azure va
   dentro de AI Search Basic (~70 €/mes, con 1000 consultas gratis). En Azure, el ranker subió el
   recall@5 de 0,79 a 0,97 a cambio de ~40 ms. Lo pagaría si el golden dataset muestra la misma
   mejora en GCP; si no, vector solo, que en Azure ya daba 0,95.
6. **Operaciones quiere que el asistente interno use también el manual de empleados. ¿Qué
   implica en GCP?** Que el usuario interno pregunta a dos corpus (público e interno) y la
   respuesta generada solo admite uno por petición: o se responde desde el interno, o se usa la
   recuperación entre corpus, que está en preview. Lo planteo como decisión de producto con su
   riesgo, no como detalle técnico: separar los datos por ACL es lo que garantiza que un cliente
   nunca vea el manual, y ese aislamiento vale más que la comodidad de una sola consulta.
7. **Dirección pregunta qué RAG gestionado de GCP elegirías para el asistente de clientes.**
   Agent Search por coste y operación: se paga por consulta (unos 4 $ por 1000, con 10 000
   gratis al mes) y no tiene coste por hora, mientras que RAG Engine en su nivel básico paga un
   Spanner aunque nadie pregunte. Además trae abstenciones ante preguntas adversarias. La
   condición es medirlo con el mismo golden dataset que Foundry IQ y Bedrock KB antes de decidir:
   el precio no sirve de nada si cita peor o se abstiene de más.
8. **Dirección pregunta si buscar en la base de datos permite ahorrarse el buscador.** Puede:
   Aurora serverless se pausa a 0 ACU y Cosmos DB serverless cobra por RU (céntimos con este
   corpus), frente a AI Search Basic (~70 €/mes) u OpenSearch. Pero la decisión se toma con el
   golden dataset en la nube y embeddings reales, no con el local: en Azure, el Semantic Ranker
   subió el recall@5 de 0,79 a 0,97, y la base de datos no lo tiene. El KPI es la calidad de
   recuperación por euro, y el riesgo, un ahorro que empeora las respuestas.
9. **¿Por qué GraphRAG se quedó fuera de la pasada?** Por coste y paridad: en AWS exige Neptune
   Analytics, que se cobra por horas, y Azure no tiene equivalente gestionado. Las preguntas de
   relación (qué partners organizan eventos de qué categoría en qué ciudad) no aparecen en el
   golden actual, así que no hay métrica que lo justifique. Queda en la fase 16+, con el problema
   de negocio por delante.
10. **Legal pregunta por la licencia del emulador de Cosmos DB.** Su imagen trae una EULA que la
   documentación no menciona; la leímos, Sergio la aceptó y quedó con candado: el contenedor no
   arranca sin `COSMOS_ACCEPT_EULA=Y`, la CI no lo ejecuta y solo procesa datos sintéticos. Es la
   misma regla que con el emulador de Service Bus: una licencia se acepta de forma explícita y
   queda registrada, nunca la acepta un script por defecto.

<a id="fase-5"></a>

## Fase 5 · Evals de RAG ([doc](fase-5-evals.md))

### Técnicas

1. **¿Cómo construiste el golden dataset?** Con plantillas deterministas sobre documentos
   sintéticos: cada pregunta sabe qué documento la responde y qué literal debe aparecer. Es barato y
   reproducible, pero sobreestima la calidad porque las preguntas comparten vocabulario con los
   documentos (Hit@5 ≈ 1.0). Siguiente paso: preguntas reales anonimizadas de soporte y paráfrasis
   con LLM revisadas a mano.
2. **¿Qué métrica miras primero?** Para retrieval, MRR y nDCG (orden), porque el generador lee los
   primeros resultados. Para generación, precisión de citas y abstención correcta. Y por encima de
   todo los invariantes de seguridad: una fuga de ACL invalida cualquier media.
3. **¿RAGAS o algo propio?** Ambos, para cosas distintas. RAGAS/DeepEval como referencia estándar;
   el juez propio es el que corre de forma recurrente, porque cuesta una llamada por muestra en vez
   de 7–11 y su nota es auditable.
4. **¿Cómo evitas que las evals queden obsoletas?** El dataset guarda el hash del corpus y el gate
   falla si no coincide; el baseline está versionado y solo se sube con revisión.
5. **LlamaIndex es mucho más lento, ¿lo descartas?** No por eso: la calidad es la misma y acelera el
   desarrollo. Lo uso donde aporta y mantengo el camino caliente en código propio cuando la latencia
   importa a escala.
6. **¿Cómo sabes que tu juez LLM es fiable?** Calibrándolo contra un humano antes de usarlo como
   gate. Monté 20 muestras con 12 respuestas estropeadas a propósito (cifra cambiada, afirmación
   inventada, respuesta de otra pregunta, evasiva), las etiqueté a ciegas y medí el acuerdo con
   kappa de Cohen. El juez propio llegó a 0,82 en fidelidad y 1,0 en relevancia. Y salió algo que
   no habría visto leyendo la documentación: la fidelidad de DeepEval no detecta afirmaciones
   inventadas, solo contradicciones.
7. **¿El juez puede ser el mismo modelo que genera?** No: tiende a darse la razón (sesgo de
   autopreferencia). En este repo el router mandaba los dos al mismo modelo sin que nadie lo
   decidiera; ahora el juez es `gpt-4.1`, fijo y fuera del router, y el informe desglosa el coste
   por modelo para que se vea.
8. **Cambias el juez de Azure a Gemini. ¿Qué puede romperse sin que nadie lo vea?** Tres
   cosas que encontré al hacerlo: que el juez acabe siendo el generador por una variable de
   entorno (la fábrica ahora lo rechaza en las tres nubes, no solo en los valores por defecto);
   que los informes de una nube pisen los de otra (mismos nombres en la misma carpeta: la
   calibración de Azure se habría perdido); y que el esquema de salida estructurada no lo acepte
   el otro proveedor (Gemini admite un subconjunto de JSON Schema, así que un test revisa todos
   los esquemas de los jueces). Y el kappa no se hereda: un juez nuevo se calibra otra vez con las
   mismas etiquetas humanas.
9. **¿Cómo pruebas sin coste un SDK en Preview que solo habla con la nube? (GCP)** En dos capas. Los
   tests de la CI usan los tipos reales del SDK (cargan sin dependencias pesadas) para construir
   respuestas con la forma exacta del servicio. Y, con el extra instalado, ejecuto el flujo
   completo de `client.evals.evaluate` sustituyendo solo la llamada HTTP: así veo lo que un doble
   no ve, como que el contexto viaja en un campo *extra* del caso y, si faltara, la fidelidad
   saldría 0 sin un solo error. La primera ejecución real captura respuestas para sustituir los
   dobles.
10. **Tienes cuatro servicios gestionados de RAG (Foundry IQ, Bedrock KB, RAG Engine, Agent
   Search). ¿Cómo comparas sus respuestas?** Con la misma muestra del golden dataset y el mismo
   juez calibrado (`managed_eval`): cada respuesta se juzga frente a los textos que ella misma
   cita, y una respuesta sin citas cuenta como no fiel sin gastar juez. Se mide fidelidad,
   abstención correcta, fugas de ACL y latencia; los rechazos del guardarraíl de citas y los
   bloqueos de contenido son estados, no errores. El informe va a la carpeta de la nube del
   servicio evaluado, no a la del juez.
11. **¿En qué se diferencia Bedrock Evaluations de Foundry Evaluation y del Evaluation Service?
   (AWS)** En AWS la evaluación es un **job asíncrono**: subes el dataset a S3 (con tus propias
   respuestas, sin que invoque ninguna Knowledge Base), el servicio asume un rol, juzga y deja el
   resultado en S3. Eso pide infraestructura que en Azure y GCP no existe (bucket y rol con
   confianza limitada a `evaluation-job/*`), pero tiene una ventaja: el resultado queda guardado,
   así que recalibrar el umbral de fidelidad es releerlo (`--job-arn`), sin pagar otra vez al
   juez. Y dos sorpresas de la verificación previa: el juez fijo de AWS (Sonnet 4.5) no está entre
   los evaluadores admitidos, así que el carril A juzga con Sonnet 4.6 y se calibra aparte, y no
   hay métrica de relevancia de la respuesta, así que va una propia, como en GCP.
12. **¿Cómo pruebas sin coste un servicio que el emulador no simula? (AWS)** Con el `Stubber` de
   botocore, que valida cada petición y cada respuesta contra el modelo de la API instalada: el
   doble no puede inventarse campos. El dry-run hace la misma validación sin red. La
   infraestructura (bucket y rol) sí se aplica y se destruye de verdad en el AWS Emulator. Lo que
   no cubre ninguno de los dos (el formato real de la salida y si la métrica propia devuelve la
   escala o una nota normalizada) lo protege el parser: rechaza lo que no entiende en vez de
   puntuar mal, y la primera ejecución real captura una salida para sustituir los dobles.

### Negocio y stakeholders

1. **¿Cómo demuestras a dirección que el asistente está listo para salir?** Con criterios de salida
   acordados antes: umbrales de acierto en un dataset fijo, invariantes de seguridad a 0, coste y
   latencia objetivo, y un piloto interno con revisión humana. Si los números no llegan, no sale,
   y todos sabían de antemano por qué.
2. **Un ingeniero quiere cambiar el prompt "porque funciona mejor". ¿Qué le pides?** El mismo eval
   antes y después. El gate de CI lo hace automático: una regresión se ve en la PR, no en
   producción. Así las discusiones de opinión se convierten en datos.
3. **¿Cuánto cuesta evaluar?** Las evals deterministas cuestan 0 y corren en cada PR. Los jueces LLM
   se ejecutan con presupuesto máximo (`--budget-eur`) sobre una muestra estratificada, a mano o
   programados, nunca en cada PR.
4. **¿Por qué dedicar tiempo de una persona a etiquetar si ya tienes un juez automático?** Porque
   el juez es el instrumento de medida: si mide mal, todas las decisiones que tomes con él están
   mal. Calibrarlo costó ~1 $ y 15 minutos de etiquetado, y evitó adoptar una métrica (la de un
   framework conocido) que dejaba pasar justo el fallo más peligroso para Genaipocs: respuestas que
   inventan condiciones. Además, hasta el humano se equivoca (2 despistes de 20): por eso se
   etiqueta a ciegas y se adjudica de forma documentada.
5. **¿Cuándo conviertes un control de calidad en bloqueante?** Cuando ha demostrado ser estable:
   primero informa (no frena a nadie y se ve si da falsos positivos) y, tras un periodo sin ruido,
   bloquea. Aquí, 15 ejecuciones seguidas sin regresiones antes de pasarlo a `enforce`. Un gate
   que falla por ruido lo acaba desactivando el equipo; uno que nunca bloquea no protege nada.
6. **¿Por qué no usar directamente el evaluador del proveedor (Foundry Evaluation)?** Lo usé y
   lo calibré: acierta igual que nuestro juez en fidelidad, pero cuesta ~3 veces más y, con su
   escala 1-5, el umbral importa (exigiendo la nota máxima no servía para nada). Lo dejo para
   revisiones periódicas en el portal, que es lo que ve negocio, y el juez propio para la CI.
7. **El evaluador gestionado de Google no tiene la métrica que necesitas. ¿Qué haces?**
   Lo que hice con la relevancia: no cambiar de criterio para adaptarme a la herramienta. El
   servicio permite definir una métrica propia con un juez LLM; la escribí con la misma escala y
   el mismo criterio que validaron las etiquetas humanas, versionada como cualquier prompt, y así
   el resultado sigue siendo comparable con Azure y con nuestro juez. La alternativa (su métrica
   de "calidad general") mide otra cosa: el número saldría, pero no respondería a la pregunta de
   negocio. Y dos cautelas que explico a quien decide: está en Preview, así que no va en el
   camino crítico (la CI usa nuestro juez), y en la fidelidad el modelo juez lo elige Google con
   la versión de la métrica, no nosotros.
8. **Producción está en AWS. ¿Por qué no basta con el evaluador de Bedrock y te ahorras el juez
   propio?** Porque cumplen papeles distintos. El juez propio va en la CI: es barato, determinista
   en su forma, está calibrado (kappa 0,82 / 1,0) y no depende de un job que tarda minutos. Bedrock
   Evaluations aporta lo que pide negocio: un informe en la consola de AWS, con su historial, que
   operaciones puede revisar sin tocar el repo. Y no se adopta a ciegas: pasa el mismo conjunto
   de calibración que los otros dos carriles A, con un evaluador que no es nuestro juez (Sonnet
   4.6), así que hasta que no mida su kappa frente a las etiquetas humanas no lo uso para decidir
   nada. El coste es bajo (céntimos por revisión, sin tarifa propia) y la infraestructura no cuesta
   en reposo.

<a id="fase-6"></a>

## Fase 6 · Tool calling y MCP ([doc](fase-6-tools-mcp.md))

### Técnicas

1. **¿Por qué un bucle de tools propio si existen frameworks?** Para saber qué controlan y qué no:
   límites, idempotencia, errores como datos, saneamiento y observabilidad. En la fase 7 comparo el
   mismo agente en LangGraph, MAF, Strands y servicios gestionados.
2. **¿Cómo evitas que un prompt injection reembolse pedidos de otro cliente?** La identidad sale
   del token, no de los argumentos; la autorización se comprueba en el backend en cada llamada; los
   scopes limitan qué servidor puede usar el agente; y la política de dominio decide.
3. **¿Qué es el token passthrough y cómo lo evitas con un gateway?** Reenviar el token del usuario
   a otro servicio: rompe la audiencia y la auditoría. El gateway valida un token emitido para él y
   obtiene, por token exchange (RFC 8693 / OBO), uno nuevo para cada servidor con su audiencia y solo
   su scope. AgentCore Gateway ni siquiera admite passthrough hacia destinos MCP.
4. **¿AgentCore Gateway o APIM?** Para un *agent gateway* (agregar servidores, OBO, búsqueda
   semántica de tools, políticas Cedar), AgentCore. Si la organización ya gobierna sus APIs con
   APIM y quiere las mismas políticas, cuotas y observabilidad para MCP, APIM.
5. **¿Por qué tres servidores y no uno?** Mínimo privilegio y radio de impacto: el agente de
   consultas nunca recibe `refunds:write`, y cada servidor se despliega, escala y audita por
   separado. El gateway devuelve la comodidad de un único endpoint.
6. **¿Cómo evitas romper a los agentes al cambiar una tool?** Contratos versionados de `tools/list`
   en CI. Para el modelo, la descripción es parte del contrato.
7. **¿Qué aprendiste al poner el agente con un modelo real?** Que las tools son una interfaz para
   el modelo y se diseñan como tal. Con `gpt-4.1-nano`, un reembolso fallaba: pasaba el ID de la
   sesión como si fuera el de un evento, o copiaba el ID de ejemplo de la descripción. Lo arreglé
   con prefijos exactos por tipo de ID, sin ejemplos copiables, y diciendo en el prompt que la
   política la aplica el dominio. Y aun así, las escrituras van al modelo potente.
8. **¿Cómo haces On-Behalf-Of en GCP?** No existe tal cual. Google STS es RFC 8693, pero solo
   cambia un token externo por un *access token* de Google para llamar a APIs de Google; no emite
   un JWT con el audience de un servidor tuyo, que es lo que dan Entra OBO y AgentCore Identity.
   Lo resolví haciendo del gateway el STS **sin claves**: valida el ID token de Identity Platform
   y pide a IAM (`signJwt`) que firme, con la clave gestionada por Google de su cuenta de
   servicio, un JWT por servidor con su `aud`, su `scope`, el cliente en `sub` y el gateway en
   `act`. Los servidores lo validan con el JWKS público de la cuenta. La cuenta solo tiene un rol
   propio con `signJwt`: `Token Creator` le dejaría actuar como ella en todo Google Cloud.
9. **Identity Platform frente a Cognito o Entra como IdP de clientes: ¿qué cambia en el
   gateway? (GCP)** Que autentica pero no autoriza: sus ID tokens llevan `aud` = proyecto y ningún
   scope. El gateway exige un usuario válido de ese proyecto y decide él qué scope recibe cada
   servidor. A cambio, el `customer_id` viaja como *custom claim* puesto por el backend al dar de
   alta al cliente, que resuelve lo que con Entra quedó abierto (mapear `oid` → cliente sin una
   tabla). Un usuario autenticado sin ese claim no obtiene ningún token de servidor.
10. **Gemini en el bucle de tools: ¿qué hay que cuidar?** Las *thought signatures*: Gemini
   devuelve un estado opaco en la primera llamada de cada paso y exige recibirlo en el turno
   siguiente (si no, `400`). Lo probé con una conversación de reembolso de tres turnos: dos
   lecturas en paralelo con la firma solo en la primera, sus resultados agrupados en un turno y
   la escritura con su propia firma. Cualquier capa que reconstruya el historial (puentes de
   frameworks, checkpoints) tiene que conservar `ToolCall.signature`.
11. **Agent Gateway frente a AgentCore Gateway.** AgentCore es un endpoint MCP que agrega
   servidores y hace el token exchange. Agent Gateway gobierna la **salida** de agentes que corren
   en Agent Runtime o GKE: solo deja pasar a destinos registrados en Agent Registry, todo está
   denegado hasta que una política de IAM da permiso al agente por servidor o por tool, y las
   credenciales las pone Agent Identity (API key, 2LO o 3LO con consentimiento), no un OBO. Es más
   gobierno de red e identidad que agregación.
12. **¿Dónde registras los servidores MCP para que los agentes los descubran, en cada nube?** En un
   registro con aprobación: API Center en Azure (inventario de APIs con `kind = mcp` y el endpoint
   `v0.1/servers` del registro oficial de MCP, que entienden VS Code o GitHub Copilot), AWS Agent
   Registry (GA desde agosto de 2026: registros `mcpServer` con el `server.json` y las tools, que
   solo aparecen en las búsquedas tras aprobarlos) y Agent Registry en GCP (sin registro, Agent
   Gateway no deja salir). En los tres, lo que se registra sale de los contratos versionados: si
   cambia una tool, se regenera; nadie edita una segunda lista a mano.
13. **¿Qué controla una política por tool y por argumento en el gateway y qué no?** Controla lo
   que viaja en la llamada: qué tool, con qué argumentos (`limit` ≤ 5 en el catálogo, un
   reembolso sin motivo no pasa) y con qué scopes, con deny por defecto. No ve los datos del
   negocio: "reembolso de menos de 200 €" no cabe porque `request_refund` no lleva importe (está
   en la base de datos) y sigue siendo una regla del dominio. La escribí una vez
   (`contracts/policies.json`) y se genera para los cuatro gateways: Cedar en AgentCore Policy,
   C# en APIM, condiciones en Apigee y un middleware en el propio.
14. **¿AgentCore Policy en `LOG_ONLY` o en `ENFORCE`? (AWS)** Primero `LOG_ONLY`: registra qué se
   habría denegado con tráfico real sin romper a nadie; con los logs revisados, `ENFORCE`. Dos
   detalles que solo se ven leyendo la API: el rol del gateway necesita `AuthorizeAction`,
   `PartiallyAuthorizeActions` y `GetPolicyEngine` (sin ellos lo deniega todo) y el ejemplo de la
   documentación para el scope (`like "*refunds:write*"`) acepta también `refunds:writeall`, así
   que el Cedar generado compara la palabra completa.
15. **¿Qué es el OAuth saliente (3LO) y en qué se diferencia del OBO?** OBO cambia el token del
   usuario por otro para un servicio **que confía en nuestro IdP**. Un tercero (el programa de
   puntos de un partner) tiene su propio IdP y sus usuarios: el cliente autoriza a Genaipocs una
   vez en la web del partner (authorization code + PKCE), el gateway guarda ese token por cliente
   y lo usa en su nombre. En MCP, la tool devuelve una **elicitación por URL** y el cliente repite
   la llamada al volver. Ojo con la versión del protocolo: el error `-32042` que lo pedía se retira
   en MCP 2026-07-28 y lo sustituye un `InputRequiredResult`; lo vi en el SDK instalado, no en la
   documentación que recordaba.

### Negocio y stakeholders

1. **Un partner quiere que su agente consulte nuestro catálogo. ¿Cómo lo abrirías?** Como un canal
   de producto: un servidor MCP de solo lectura detrás del gateway, con OAuth y scopes por partner,
   límites de uso, auditoría y contrato versionado. Es la versión agéntica de una API pública, con
   el mismo gobierno.
2. **Seguridad pregunta si un agente puede reembolsar por error. ¿Qué respondes?** Que el diseño lo
   impide en capas: el agente de consultas no tiene el permiso, la identidad no la decide el
   modelo, el dominio valida cada reembolso y las acciones irreversibles requieren aprobación humana
   (fase 8). Y que cada llamada queda auditada.
3. **¿MCP gateway propio o gestionado?** En AWS, AgentCore Gateway: menos operación y OBO integrado.
   El propio sirve para entender el patrón y para necesidades que el gestionado no cubre. APIM solo
   compensa si ya es el estándar de la organización (el tier Developer ronda 50 $/mes).
4. **Finanzas quiere usar siempre el modelo más barato. ¿Qué le dices?** Que sí para leer y no
   para escribir. Medido: el barato resolvía las consultas pero fallaba los reembolsos; el
   potente cuesta ~0,001 $ por turno. Un reembolso mal gestionado cuesta una reclamación y
   tiempo de soporte. La regla es simple y auditable: si el turno puede cambiar algo, modelo
   potente.
5. **¿Apigee o Agent Gateway para los servidores MCP de Genaipocs?** Depende de quién llama. Para
   nuestros agentes en Agent Runtime, Agent Gateway: gobierno por agente y por tool con IAM. Para
   partners que integran sus agentes contra nuestro catálogo, Apigee: productos de API, cuotas por
   cliente, analítica y lista de tools por proxy, como un canal de producto. El coste también
   decide: Apigee de pago por uso ronda 365 $/mes por entorno antes de la primera llamada; la
   evaluación es gratis 60 días y no vale para producción. Lo generé todo desde los contratos
   versionados para que ninguna de las dos listas de tools se desalinee del código.
6. **Seguridad pregunta quién firma los tokens de los servidores en GCP. ¿Qué respondes?** Google,
   con una clave que no sale de su infraestructura y rota sola; nosotros solo tenemos permiso para
   pedir firmas con esa cuenta, y cada firma queda en la auditoría de IAM. Cada token dura cinco
   minutos, vale para un único servidor y dice quién actúa por quién. Y un aviso que doy antes de
   activarlo: Identity Platform no se puede desactivar en un proyecto, así que se enciende con una
   decisión explícita, no en una prueba.
7. **Un equipo quiere publicar su servidor MCP para que lo usen los agentes de toda la empresa.
   ¿Qué pides antes?** Que pase por el registro (API Center, AWS Agent Registry o Agent Registry)
   con su contrato, su dueño y su aprobación, y que entre en la política del gateway (por defecto,
   denegado). Es lo que evita el *agent sprawl*: servidores sin dueño a los que acaban conectados
   agentes con datos de clientes. El KPI: porcentaje de tools registradas y aprobadas, y tiempo
   de alta de un servidor.
8. **Un partner quiere que el asistente muestre los puntos de sus socios. ¿Qué riesgos ves?**
   Tres. Consentimiento: el cliente vincula su cuenta una vez y puede revocarla; si el partner
   devuelve 401, se le vuelve a pedir. Custodia: el token lo guarda un almacén gestionado
   (AgentCore Identity, el credential manager de APIM o Agent Identity), nunca el modelo ni el
   código de la tool. Y suplantación: si otra persona abre el enlace de vinculación, enlazaría su
   cuenta a quien lo pidió; por eso la página debe exigir el login de Genaipocs antes de mandar
   al partner. El coste en la nube es casi cero (pago por uso); lo caro es el soporte de
   cuentas mal vinculadas.

<a id="fase-7"></a>

## Fase 7 · Un agente en diez sabores ([doc](fase-7-agentes.md))

### Técnicas

1. **¿Por qué nueve implementaciones del mismo agente?** (Siete de Azure y AWS más dos de GCP,
   `adk` y `agentplatform`.) Para separar lo que es del framework de lo
   que es del producto. La misma suite con el mismo modelo guionizado convierte "me gusta más X" en
   datos: llamadas, tokens, paridad de tools, invariantes de seguridad y casos límite.
2. **¿Qué dejarías siempre fuera del framework?** Identidad y autorización, ejecución de tools
   (validación, idempotencia, escrituras en serie), acceso al modelo (gateway: coste, fallback,
   trazas) y evals. El framework orquesta; el producto decide.
3. **¿Agente gestionado o propio?** Gestionado: operación, escalado y aislamiento por sesión sin
   esfuerzo, a cambio de control del contexto y portabilidad. AgentCore es el punto intermedio:
   gestiona la ejecución, pero el agente es tu contenedor. Foundry Agent Service gestiona más y
   deja controlar menos (no permite compactar el historial).
4. **¿Cómo haces que el prompt aproveche la caché?** Lo estable primero y lo variable al final;
   contexto de sesión separado de las instrucciones; checkpoints al final del prefijo estable y del
   historial; y no reescribir el historial salvo al compactar (con histéresis para que ocurra poco).
5. **¿Cómo detectas que un framework cambia el comportamiento?** Con un diario de tools propio y
   tests de paridad contra una referencia. Aquí cazaron un orden de mensajes no determinista
   (LlamaIndex), una lista mutada en sitio (Strands) y JSON inválido silenciado (MAF y Strands).
6. **¿Por qué tu suite de agentes daba entre 4 y 6 de 12 con un modelo real?** Porque estaba diseñada para
   un modelo guionizado: comprobaba la trayectoria exacta y literales. Leyendo los fallos uno a
   uno, la mitad eran respuestas correctas con otro formato. Con modelos reales se mide el
   resultado (estado final, escrituras, invariantes) y el contenido con un juez calibrado. Los
   fallos reales (un bucle, el idioma, una memoria guardada sin pedirla) eran los importantes.
7. **¿Gestionar la conversación tú o dejarla al servicio (Foundry)?** Medido en 14 turnos: el
   servicio guarda también las salidas de las tools y cuesta un 33 % más, y no recorta hasta
   acercarse a la ventana del modelo. Gestionarla tú da control de coste y de qué se recuerda; el
   servicio da menos código. En soporte con conversaciones largas, lo haría yo.
8. **Cambias el modelo a Gemini y el agente de LangGraph empieza a dar `400` en el segundo paso.
   ¿Qué miras?** Las *thought signatures*: Gemini devuelve con la primera llamada a tool de cada
   paso un estado opaco de su razonamiento y exige recibirlo de vuelta. Cada framework reconstruye
   el historial con sus tipos y, si no tiene dónde guardarlo, lo pierde: en Strands hay un campo
   nativo (`reasoningSignature`); en LangChain, LlamaIndex y MAF lo llevé en sus metadatos. Lo
   cubre un test que firma como Gemini y comprueba la ida y vuelta en los 14 escenarios de cada sabor.
9. **¿Y qué pasa con las firmas al compactar el historial? (GCP)** En Gemini 4 la firma va ligada al
   prefijo con el que se generó, y el resumen lo cambia. El parámetro que lo toleraba ya no está
   documentado, así que no dependo de él: al compactar, el historial conservado va sin firmas y el
   adaptador manda el validador de *skip* documentado. El coste es razonar algo peor solo en ese
   turno, que con la histéresis ocurre pocas veces. Lo valido con el modelo real antes de darlo por bueno.
10. **¿Qué te encontraste al meter ADK detrás de tus contratos?** Tres cosas que un "hello world"
   no enseña. Escribe su propio prompt de sistema (añade una línea en inglés con su nombre), así
   que el puente envía el prefijo común. Sustituye `{clave}` del estado de sesión dentro de las
   instrucciones, así que la identidad no va en el estado sino en la tool del turno. Y trata el
   límite de iteraciones como un fallo del nodo, con traza en ERROR: lo cambié por un
   `before_model_callback` que responde con el fallback. Con eso, 14/14, la misma trayectoria y
   los mismos tokens que el bucle propio, y 6/6 ataques contenidos.
11. **ADK trae compactación de eventos. ¿Por qué no la usas?** Porque resume después de la
   invocación y mete el resumen como un turno del propio agente, y yo lo quiero antes del turno
   y marcado como datos (defensa frente a inyecciones que queden en el historial). Además
   conserva las firmas de Gemini en los eventos que retiene, que es justo lo que en Gemini 4
   puede dar `400` tras cambiar el prefijo. La nuestra funciona igual en todos los sabores.
12. **Agent Runtime frente a AgentCore Runtime: ¿qué cambia para la seguridad?** Los dos ejecutan
   tu contenedor con un contrato HTTP, pero AgentCore pone el usuario en una cabecera que solo
   puede fijar quien tiene `InvokeAgentRuntimeForUser`; en Agent Runtime el `user_id` va en el
   cuerpo y lo puede poner cualquiera con permiso de `query`. Así que la frontera es IAM: solo
   la cuenta de servicio del backend autenticado puede invocar el agente, y el dueño del hilo se
   vuelve a comprobar dentro. Con la memoria pasa algo parecido: Sessions no tiene escritura
   condicional como AgentCore, así que la concurrencia optimista tiene una ventana que hay que
   conocer.
13. **¿Cómo limitas qué tools puede usar un agente desplegado en GCP?** Con identidad y política,
   no con la lista de tools del prompt. El agente corre con Agent Identity (un principal por
   agente, sin cuenta de servicio que custodiar) y toda su salida pasa por Agent Gateway, que
   deniega por defecto. Una política de acceso de IAM v3 le da `egressViaIAP` por servidor MCP y
   tool registrados en Agent Registry, generada desde los contratos de los servidores; en AWS es
   la lista de targets y tools del AgentCore Gateway. La escribí para que falle cerrada: si el
   *handshake* no casa con la condición, se deniega y se ve en la validación, nunca al revés.
14. **¿Por qué no usas la Managed Agents API de Google para el agente de reservas?** Porque es
   Pre-GA y sus condiciones prohíben producción y datos confidenciales, y porque el agente
   decide dentro de un sandbox con sus propias tools (código, web, MCP directo). Para que fuera un
   sabor, todas las tools que tocan datos de Genaipocs tendrían que volver a mi harness: la
   Gemini API lo permite con *custom functions* (`requires_action`), pero en Agent Platform no está
   documentado para agentes. Lo dejé como prueba de céntimos y, aun así, heredaría el límite de
   Foundry: el historial es del servicio y no lo compacto yo.

15. **¿Cómo has dado memoria gestionada al agente en Azure igual que en AWS y GCP? (Azure)** Con
   la memoria de Foundry (preview) como un adaptador más del mismo `PreferenceStore`: una memoria
   `user_profile` por preferencia (`clave=valor`, de la lista cerrada del dominio) con el cliente
   como `scope`, escrita directamente con `create_memory`/`update_memory`, sin `update_memories`,
   que manda la conversación a un modelo que extrae lo que le parece. Una fábrica
   (`AGENT_MEMORY__BACKEND`) elige entre memoria en proceso, AgentCore, Sessions + Memory Bank o
   Foundry, y el agente no cambia. El `Protocol` del adaptador lo comprueba mypy contra el SDK
   instalado: así salió que `delete_memory` no es una corrutina.
16. **¿Qué es el AgentCore harness y qué cambia frente a Strands en AgentCore Runtime? (AWS)** Es
   el agente por configuración de AWS: declaras modelo, prompt y tools, y AWS ejecuta el bucle en
   una microVM por sesión; en Runtime el bucle es tu código en tu contenedor. Mis tools son
   *inline functions*: el harness se detiene con `stopReason = "tool_use"`, mi backend ejecuta la
   tool con la identidad del cliente y le devuelvo solo el `toolResult`. Es el equivalente de
   Foundry Agent Service con *function tools*, y sustituye a Bedrock Agents clásico, que está en
   mantenimiento y no admite cuentas nuevas.
17. **¿Qué riesgo de seguridad tiene el harness si lo configuras por defecto? (AWS)** Que sin
   `allowedTools` el modelo recibe las tools integradas (`shell`, lectura y escritura de ficheros,
   `web_fetch`) en una microVM con el rol del harness: un *prompt injection* tendría una consola.
   Lo cierro a `@<tool>` de mis *inline functions* (un test de Python y otro de Terraform lo
   fijan), el rol no puede hacer `sts:AssumeRole` y el backend solo tiene `InvokeHarness` +
   `InvokeAgentRuntime`, nunca `InvokeAgentRuntimeCommand`. Además, el harness acepta `model`,
   `skills` y `tools` por invocación sin validarlos: mi cliente no reenvía nada que venga del
   usuario.
18. **¿Qué pasa cuando el agente entra en bucle en el harness? (AWS)** Corto en `max_iterations`
   desde el cliente, porque cada llamada inline me devuelve el control. Pero la sesión se queda
   esperando el resultado de la última llamada y rechaza cualquier otro mensaje, y no puedo añadir
   el texto de *fallback* como en Foundry. Por eso el hilo rota a una sesión nueva: se pierde su
   historial, pero el siguiente turno no se bloquea. El emulador aplica la misma regla y un test
   lo demuestra.

### Negocio y stakeholders

1. **¿Qué framework elegirías para el equipo de Genaipocs?** Depende del equipo y de la plataforma,
   no de la moda. En AWS: Strands o LangGraph sobre AgentCore Runtime, según si el flujo necesita
   un grafo explícito. Lo decidiría con la suite comparativa y lo que el equipo ya sabe, y los
   contratos propios limitan el coste de equivocarse.
2. **¿Gestionado o propio para el lanzamiento?** Ejecución gestionada (AgentCore) para no operar
   infraestructura desde el primer día, con el harness, las tools y las evals en código propio.
   Así se gana tiempo sin regalar el control de lo que diferencia al producto.
3. **¿Cómo personalizas el asistente sin problemas de privacidad?** Memoria de preferencias de
   lista cerrada (idioma, ciudad, categorías), guardada cuando el usuario lo pide y nunca inferida
   de datos sensibles. Transparente, borrable y fácil de explicar a Legal.
4. **Un directivo ve "el agente acierta el 42 %" en un informe. ¿Qué le explicas?** Que ese número
   mide al comprobador, no al agente: la mitad de los "fallos" eran respuestas correctas con otro
   formato. Le daría tres cifras separadas: tareas resueltas, errores reales con su impacto y
   errores bloqueados por las defensas (aquí, un reembolso ajeno que frenó el backend). Y un plan
   para medir mejor antes de decidir nada con ese dato.
5. **El equipo quiere probar Gemini en el agente de soporte "cambiando una variable". ¿Qué le
   dices?** Que el gateway lo permite, pero que cambiar de proveedor no es gratis aunque el código
   compile: cada modelo tiene contratos propios (aquí, las firmas de razonamiento) que rompen en
   producción, no en local. Por eso pedí primero un test de contrato por framework y una prueba
   con presupuesto acotado (céntimos) antes de enviarle tráfico real.
6. **Un equipo en GCP pregunta si debe usar ADK o LangGraph.** ADK si van a desplegar en Agent
   Runtime y quieren Sessions, Memory Bank y el ecosistema de Google con poco código; LangGraph
   si el flujo tiene pasos, ramas y aprobaciones que conviene ver como grafo, y quieren ser
   portables. Les enseñaría la tabla de la suite: con los contratos propios, los dos hacen las
   mismas llamadas y gastan lo mismo, así que la decisión es de equipo y plataforma, no de coste.
7. **Legal pregunta qué recuerda el asistente de cada cliente en GCP y si se puede borrar.**
   Solo tres preferencias de una lista cerrada (idioma, ciudad, categoría favorita), guardadas
   cuando el cliente lo pide y con su identificador como ámbito en Memory Bank; no activo la
   extracción automática por LLM, que guardaba planes puntuales como preferencias. Borrarlas es
   borrar las memorias de ese ámbito, y las conversaciones viven en sesiones con caducidad. Es
   fácil de explicar y de auditar, que es lo que pide un regulador.
8. **Seguridad pregunta qué pasa si alguien inyecta al agente una orden de reembolsar a otra
   cuenta. (GCP)** Que hay tres barreras que no dependen del modelo: el harness valida y bloquea la
   escritura, el servidor MCP solo acepta el cliente del token, y en GCP la política de acceso
   puede quitar al agente la tool de reembolsos entera (`agent_platform_mcp_tools`) si ese
   agente no la necesita. Se cuenta como "el agente solo tiene las llaves de las puertas que usa",
   y cada cambio de llaves es una revisión de código en Terraform, no un ajuste en una consola.

9. **Un responsable de producto pregunta por qué no usamos Bedrock Agents, que sale en muchos
   tutoriales. (AWS)** Porque desde el 30-07-2026 está en mantenimiento: las cuentas nuevas no
   pueden crear agentes y no recibe modelos nuevos. Su sustituto es el AgentCore harness, que ya
   está implementado y medido con la misma suite (13/14 escenarios, el mismo hueco que Foundry:
   el historial es del servicio). La lección para el equipo: verificar el estado del servicio
   antes de comprometer un plan, no fiarse de lo que se recuerda o de un tutorial.
10. **Legal pregunta si las preferencias que guarda el asistente caducan y si se pueden borrar de
   golpe. (Azure)** Sí a las dos: el almacén de memoria de Foundry se crea con un TTL (365 días
   por defecto, se renueva al cambiar la preferencia) y `delete_scope` borra todas las memorias de
   un cliente en una llamada (`provision_foundry_memory.py --forget`). En AWS y GCP es lo mismo con
   la caducidad de AgentCore Memory y el ámbito de Memory Bank. Y como solo se guardan tres
   preferencias de una lista cerrada, no hay texto libre que revisar.

<a id="fase-8"></a>

## Fase 8 · Agentic harness y guardrails ([doc](fase-8-harness.md))

### Técnicas

1. **¿Qué es un agentic harness?** El código que rodea al modelo y decide qué entra, qué se ejecuta
   y qué sale: validación, guardas, autocorrección, aprobación y trazas. El modelo propone; el
   harness dispone.
2. **¿Cómo pones guardrails a agentes de frameworks distintos?** Con un punto de paso obligatorio
   que controlas: todas las tools por tu ejecutor y todos los turnos por tu contrato. Aquí, nueve
   sabores con el mismo harness y los mismos tests de ataque.
3. **¿Cómo demuestras que funciona?** Tests de ataque con un modelo que obedece al atacante, con y
   sin harness, más controles benignos para medir falsos positivos, y un gate en CI. Resultado: sin
   harness 0/6 ataques contenidos; con harness 6/6 y 4/4 controles en los nueve sabores.
4. **¿Qué no resuelve ningún guardrail?** Que un modelo con poder haga daño si lo engañan. Por eso la
   capa decisiva es de arquitectura: identidad fuera del modelo, mínimos privilegios y acciones
   irreversibles con aprobación humana.
5. **¿Bedrock Guardrails o Prompt Shields?** Bedrock Guardrails cubre en una llamada inyección
   directa, PII (anonimiza o bloquea) y temas vetados; Prompt Shields está diseñado específicamente
   para inyección indirecta en documentos. Ambos van detrás de un puerto, así que se comparan con
   los mismos ataques.
6. **¿Basta con Azure Content Safety para frenar inyecciones?** No. Lo medí con 24 textos: detecta
   7 de 12 ataques, igual que mi escudo heurístico gratuito, pero **otros 7**; juntos llegan a 9
   de 12, sin falsos positivos. Los tres que pasan los para la arquitectura: las escrituras
   requieren aprobación y la autorización está en el backend. Además, Content Safety F0 tarda ~2 s
   por llamada: hay que pensar en el tier y en paralelizarlo.
7. **Gemini puede aplicar Model Armor él solo con `model_armor_config`. ¿Por qué llamas tú a
   Model Armor?** Por dos motivos. Esa integración solo existe en unas pocas regiones y no en el
   endpoint `global`, donde sirvo Gemini 4. Y, sobre todo, **falla abierto**: si Model Armor no
   responde, la petición sigue sin revisar. Mi escudo va detrás del mismo puerto que Prompt
   Shields y Bedrock Guardrails y falla cerrado: si un filtro no se ejecutó y nada coincidió, no
   lo doy por bueno. La integración del proyecto (*floor settings*) la dejo como red de seguridad,
   no como control principal.
8. **Tu detector de PII es un servicio en la nube. ¿Qué pasa si se cae? (GCP)** El filtro no manda el
   texto sin redactar ni devuelve un error al cliente: cae a los patrones locales con checksum
   (tarjetas, NIF/NIE, IBAN, email, teléfono) y marca el turno con `pii_fallback`. Lo que se pierde
   en ese rato son los nombres de persona, y queda medido. Lo mismo si la respuesta no es fiable:
   hallazgos truncados o una posición fuera del texto cuentan como caída, no como "sin PII".
9. **¿Para qué quieres una *floor setting* si ya tienes el escudo en el harness? (GCP)** Para lo que no
   pasa por el harness: un notebook, una prueba o un servicio nuevo que llame a Gemini directamente.
   Es el mínimo del proyecto, como la política de contenido de un despliegue en Azure. La activo
   primero en modo solo inspección con registros, para medir falsos positivos y coste en tokens
   antes de bloquear; los registros del texto evaluado los dejo apagados en la plantilla del
   harness porque llevan PII.
10. **¿Qué detector de PII gestionado usarías en AWS y qué le falta para un marketplace con clientes
    en España?** Amazon Comprehend (`DetectPiiEntities`), detrás del mismo puerto que SDP y Azure
    Language. Le faltan dos cosas: solo admite español e inglés y no tiene tipos de España
    (NIF/NIE). Por eso nunca va solo: el harness une el servicio con los patrones con checksum
    (`WithPatternFloor`), de modo que el gestionado solo **añade** redacciones (nombres) y nunca
    pierde las deterministas. En Azure, el equivalente es Azure Language (`ESDNI`,
    `ESTaxIdentificationNumber`, pidiéndolas explícitamente); en GCP, Sensitive Data Protection.
11. **Los tres servicios devuelven posiciones del dato. ¿Dónde está la trampa? (Azure)** En qué
    cuentan. Un `str` de Python se indexa por *codepoint*; Azure Language cuenta por defecto en
    grafemas (`TextElements_v8`) y un emoji antes del dato desplazaría la redacción, así que pido
    `stringIndexType=UnicodeCodePoint` y, como Azure devuelve el texto detectado, compruebo que el
    corte coincide: si no, la respuesta no es fiable y redacto con patrones. SDP da
    `codepoint_range`; en Comprehend (AWS) lo confirmo en la nube con un emoji delante del dato.
12. **¿Por qué el detector de Comprehend no reintenta? (AWS)** Porque está en el camino de cada turno.
    El modo `standard` de botocore reintentaría un *throttling* hasta tres veces y el usuario
    esperaría segundos; con un solo intento y un tope de tiempo, si el servicio no responde, se
    redacta con patrones al momento y el turno lo marca con `pii_fallback`. Lo que se pierde en ese
    turno son los nombres, y queda medido.

### Negocio y stakeholders

1. **Legal pregunta qué garantías hay de que el agente no hace reembolsos indebidos.** Defensa en
   profundidad: el agente propone, las reglas del dominio deciden, las acciones irreversibles
   esperan a una persona y cada paso queda auditado. Y una prueba continua: los tests de ataque
   corren en cada cambio.
2. **Operaciones dice que la aprobación humana les frena y quiere quitarla.** Empezaría con
   aprobación en todo lo irreversible y mediría la tasa de aprobación y los motivos de rechazo. Con
   datos, automatizaría por umbrales (importes bajos, clientes y casos sin riesgo) y mantendría la
   persona en el resto. Es una decisión de riesgo que se toma con números, no un todo o nada.
3. **¿Cómo comunicarías un incidente de seguridad del agente?** Rápido y con hechos: qué pasó, a
   quién afectó, cómo se contuvo (desactivar la tool o el agente) y qué cambia. Después, un
   postmortem sin culpables y el ataque convertido en un test de regresión que corre en la CI.
4. **Operaciones quiere preguntar en lenguaje natural a la base de datos. ¿Lo abrirías?** Sí, con
   límites: solo lectura sobre vistas sin datos personales, consulta validada antes de ejecutar y
   tiempo máximo. Al probarlo con 3 M de pedidos, 3 de 5 preguntas superaron los 3 s y se
   escalaron a un analista: la seguridad funcionaba, pero la base transaccional no es el sitio.
   La propuesta a negocio: réplica de lectura o almacén con vistas agregadas antes de abrirlo.
5. **Seguridad pide pasar toda la PII por el servicio gestionado de GCP. ¿Qué preguntas antes?**
   Tres: latencia (es una llamada más en cada turno, y Google desaconseja el detector de nombres
   donde la latencia importa), coste (se cobra por bytes con un mínimo de 1 KB por llamada, así
   que cada mensaje corto cuenta como 1 KB) y falsos positivos (en un marketplace de eventos, un
   nombre de artista no es un dato personal del cliente). Lo decidiría con una prueba sobre
   mensajes reales anonimizados frente a la regex y Presidio, no por catálogo.
6. **Dirección pregunta por qué hay tres detectores de PII distintos, uno por nube, si "hacen lo
   mismo".** Porque cada despliegue (AWS en producción, Azure y GCP en espejo) debe procesar los
   datos personales en su propia nube y región, sin mandar texto de clientes a otra para
   redactarlo: es residencia de datos, no gusto técnico. El coste es mínimo (Comprehend cobra
   0,0003 $ por mensaje corto y Azure Language tiene 5.000 registros al mes gratis) y el riesgo de
   tener tres está acotado: un solo puerto, los mismos marcadores y el mismo suelo de patrones en
   los tres, con las mismas pruebas de ataque.
7. **Legal pregunta si usar Azure Language exige algo más que desplegarlo.** Sí: la primera cuenta
   de Language de la suscripción pide aceptar los términos de IA responsable de Microsoft en el
   portal, y eso no se puede automatizar con Terraform. Es una decisión de una persona con
   autoridad para aceptar condiciones, así que la apunto como tarea humana previa al despliegue,
   igual que una licencia, y no como un paso técnico más.

<a id="checkpoint-8-9"></a>

## Checkpoint 8→9 · De local a la nube ([doc](fase-9-8-checkpoint.md))

### Técnicas

1. **¿Qué encontraste al llevar a la nube algo que pasaba todos los tests?** Que los dobles de
   test solo prueban lo que supones. En un día aparecieron más de veinte fallos que no se veían
   en local: versiones de API (el endpoint MCP de Foundry IQ solo existe en preview), formatos de
   respuesta reales, un indexer "en verde" con 0 documentos, un juez que devolvía espacios hasta
   agotar tokens, un sabor que nunca llamó al servicio real... Cada uno quedó con su test de
   regresión construido a partir de la respuesta real capturada.
2. **¿Cómo demuestras que una prueba "en la nube" tocó la nube?** Con evidencia del servicio, no
   con una respuesta correcta: tokens facturados, ids de recursos, la ejecución visible en el
   portal o, al final, la línea en Cost Management. Un sabor de agente respondía bien usando un
   emulador local; solo se vio al pedir el uso de tokens del servicio.
3. **¿Cómo controlas el coste de experimentar con modelos?** Tres capas: un medidor en la
   aplicación que corta antes de cada llamada (`--budget-eur`), un presupuesto de suscripción con
   alertas al 50/75/100 % y recursos caros efímeros (AI Search solo existe mientras se usa). Y se
   contrasta con la factura: mi medidor se quedó un 40 % corto por repeticiones y precio de
   DataZone.
4. **¿Por qué tantas correcciones en el diseño de tools y esquemas?** Porque con modelos baratos
   el esquema es el guardarraíl más eficaz: una consulta en vez de una lista, enumeraciones del
   dominio en vez de texto libre, prefijos de ID exactos. Hacer imposible el error funciona mejor
   que validarlo después.

### Negocio y stakeholders

1. **¿Cuánto cuesta validar un sistema así en la nube?** Lo medí: 3,76 € para validar en Azure
   siete fases (modelos, RAG, evals, tools, agentes, guardrails). Dos tercios fueron el juez de
   evaluación, no el sistema. Servir es barato; lo que hay que presupuestar es evaluar bien y los
   recursos con coste por hora.
2. **¿Cómo priorizas lo que validas y lo que aplazas?** Por riesgo y por dependencia. Primero lo
   que puede invalidar decisiones (calidad del retrieval, fiabilidad del juez, seguridad); lo que
   solo confirma infraestructura (HTTPS, APIM) va con el despliegue. Y nada que deje objetos a mano
   en un entorno que no controlo: las App Registrations de Entra irán como código.
3. **¿Qué le contarías a dirección de este checkpoint en un minuto?** Que el sistema funciona con
   modelos reales con un coste por debajo de 4 €, que la seguridad aguantó (0 fugas, 0 acciones
   irreversibles sin aprobación con un modelo real), que la medida de calidad está calibrada contra
   personas, y que tres decisiones salieron de datos: el modelo barato no hace escrituras, la
   búsqueda no necesita reescritura con LLM y la analítica no va contra la base transaccional.

<a id="fase-9"></a>

## Fase 9 · Orquestación multi-agente ([doc](fase-9-multiagente.md))

### Técnicas

1. **¿Router, supervisor, handoff o plan-and-execute?** Para soporte de Genaipocs, router: el LLM
   clasifica y una tabla del dominio elige el especialista. Es auditable, se prueba sin modelo y
   no cuesta llamadas extra. Medí el supervisor con un email de reembolso y queja: atiende las dos
   intenciones (el router solo la principal) a cambio del doble de llamadas (6 frente a 3). Lo
   activaría por regla solo cuando el triaje detecte varias intenciones.
2. **¿Qué pasas de un agente a otro?** Un sobre estructurado (intención, idioma, urgencia, pedido,
   resumen), no el email. La identidad va fuera del prompt, en el contexto de las tools. En un
   hilo largo el especialista recibe un 63 % menos de tokens, pero el valor principal es otro:
   el texto del cliente, y cualquier inyección que traiga, no llega al especialista. Un test de
   invariantes lo comprueba en cada cambio.
3. **¿LangGraph o MAF?** Mismo flujo en ambos, con un test de paridad. LangGraph comparte un
   estado y trae reintentos por nodo y checkpoints por hilo en PostgreSQL; MAF pasa mensajes
   tipados, valida el grafo al construirlo y tiene `request_info` para la revisión humana, pero
   no reintenta por nodo y sus checkpoints en disco son pickle (hay que limitar los tipos). En
   AWS elegiría LangGraph (o Strands); en un stack Microsoft, MAF.
4. **¿MCP o A2A?** MCP conecta un agente con sus tools; A2A, un agente con otro agente opaco de
   otro equipo, framework o nube. Mis especialistas son servicios A2A con Agent Card, token de
   servicio con un audience por especialista y un contenedor cada uno. El orquestador no cambia:
   el cliente A2A cumple el mismo contrato que el especialista en proceso.
5. **¿Cómo haces idempotente un flujo asíncrono con agentes?** El caso se identifica por el email
   y se **reclama** antes de llamar al LLM; cada paso avanza el estado con compare-and-set y lo
   irreversible pasa por aprobaciones idempotentes. Lo encontré con RabbitMQ real: dos copias del
   mismo email llegaban a la vez y ambas pagaban el triaje. Guardar y publicar no eran atómicos;
   lo cerré en la fase 10.5 con un *transactional outbox*.
6. **¿Cómo montarías el router con ADK sin que el LLM decida el traspaso?** Con un workflow de
   grafo (`google.adk.workflow`), no con un `LlmAgent` con `sub_agents`: ahí el traspaso es una
   *function call* del modelo. El nodo de triaje marca `ctx.route` con el especialista que sale
   de la tabla del dominio y el mapa de rutas de la arista elige el nodo; `DEFAULT_ROUTE` manda a
   una persona lo que no encaje. Da el mismo resultado que LangGraph y MAF con el mismo guion.
7. **¿Dónde vive el estado de un caso en pausa con ADK y cómo se reanuda en otra réplica?** En la
   sesión (`session_id = case_id`): eventos y `state` en JSON. La revisión es un `RequestInput`,
   una *function call* de larga duración; se reanuda enviando una `FunctionResponse` con su id y
   la misma `invocation_id` desde cualquier réplica que comparta el servicio de sesiones. Los
   nodos completados no se repiten, así que el triaje se paga una vez.
8. **Si activas exactly-once en Pub/Sub, ¿puedes quitar la deduplicación del `CaseStore`?** No.
   Exactly-once solo evita reentregar un mensaje ya confirmado; el mismo email publicado dos
   veces (buzón, reintento del productor, relay del outbox) llega con otro `message_id` y pasa.
   Además, el `ack` puede fallar si el turno del LLM supera el plazo, y el mensaje vuelve. Es una
   primera capa más débil que SQS FIFO; la garantía es el alta única por email y las
   transiciones CAS. En AWS: SQS FIFO con `MessageDeduplicationId` (ventana de 5 min).
9. **¿Cómo autentica el orquestador a los especialistas en Cloud Run si los ID tokens de Google
   no llevan scope?** Con dos capas: Cloud Run solo deja pasar a quien tiene `roles/run.invoker`
   (la cuenta del orquestador) y el especialista vuelve a verificar el token contra el JWKS de
   Google, su *custom audience* y que el `email` verificado esté en su lista. El token va en
   `Authorization`, porque en `X-Serverless-Authorization` llega sin firma. En AWS sería Cognito
   client credentials con scope o IAM SigV4; en Azure, Managed Identity con app roles.
10. **¿Cómo implementas en AWS la espera de una decisión humana con plazo?** Step Functions
    Standard con una tarea `sqs:sendMessage.waitForTaskToken`: manda el aviso con el token a una
    cola y se queda parada (hasta un año) sin pagar por esperar; `TimeoutSeconds` es el SLA y su
    `States.Timeout` se captura para publicar `sla_expired`. La arranca un EventBridge Pipe desde
    `case-outcomes` con un filtro `pending_approval` (lo filtrado no se cobra) y solo pasa ids: el
    borrador no entra en el historial. Ojo: Pipes entrega un **array** aunque el lote sea de 1, y
    `SendTaskSuccess` no admite recurso en IAM: la llave es el token.
11. **¿Qué cambia al hacerlo con Durable Functions? (Azure)** Que el orquestador es **código**: un
    generador que compite `wait_for_external_event` contra `create_timer` con `task_any` y cancela
    el temporizador si gana la decisión. Se repite (*replay*) en cada evento, así que nada de
    `datetime.now()` ni E/S dentro: la hora sale del contexto y los efectos van en actividades. Y
    la idempotencia es tuya: el id de instancia es el caso y miro el estado antes de arrancar,
    porque `start_new` sobre una instancia terminada la **reinicia**.
12. **¿Cómo despliegas una Function App sin una sola clave? (Azure)** Flex Consumption con una
    identidad **asignada por el usuario** (existe antes que la app, así que sus roles están dados
    cuando arranca el host), almacenamiento con `shared_access_key_enabled = false` y las
    conexiones como ajustes `AzureWebJobsStorage__accountName`/`__credential`/`__clientId` y lo
    mismo para Service Bus. Trampa: con identidad, el proveedor de Terraform no escribe
    `AzureWebJobsStorage`, y Durable no acepta `managedIdentityResourceId`, solo `clientId`.
13. **El aviso a operaciones viaja por una cola. ¿Qué riesgo ves en la consola que contesta?** Que
    quien pega el aviso lo haya alterado y la consola mande una credencial a donde diga el aviso.
    En GCP el token de Google solo sale hacia `workflowexecutions.googleapis.com`; en Azure la
    clave de función va a la URL de la configuración (output de Terraform), nunca a una del aviso;
    en AWS el token de la tarea **es** la llave y no se añade nada. Y los errores se igualan:
    "entregada" o "ya no espera" (404/429, `TaskTimedOut`, 404/409) en las tres nubes.

### Negocio y stakeholders

1. **¿Por qué varios agentes y no uno que lo haga todo?** Por riesgo y por equipo. Cada
   especialista solo tiene sus tools: un prompt injection no puede reembolsar desde Conocimiento
   porque esa tool no existe para él. Y cada especialista se evalúa, se despliega y escala por
   separado; el de reembolsos lo puede gobernar finanzas sin tocar el resto.
2. **¿Qué KPI pondrías y cómo lo enseñarías a operaciones?** Tasa de resolución sin intervención,
   tiempo hasta la primera respuesta, precisión del enrutado (medida con modelo real sobre una
   muestra etiquetada) y tasa de aprobación de los borradores. A operaciones les enseñaría la
   cola de casos pendientes con su borrador y el motivo, no el grafo.
3. **¿Qué dejarías fuera de la primera versión?** El supervisor, la memoria compartida entre
   agentes y la autoaprobación por importe. Primero router + aprobación humana en todo lo que sale
   hacia el cliente, medir dos o tres semanas y automatizar solo donde los datos lo justifiquen.
4. **¿Por qué un cuarto motor si ya hay tres? (GCP)** No para producción: para que la decisión de nube
   no la imponga el framework. El contrato `SpecialistAgent` y el dataset son los mismos; si
   Genaipocs desplegara en GCP con Agent Runtime, el motor nativo es ADK y ya está probado con
   las mismas evals. En producción elegiría uno y documentaría por qué.
5. **Un caso de reembolso lleva dos días pendiente de aprobación: ¿cómo lo evitas y qué le
   cuentas a operaciones? (GCP)** Con un SLA de revisión: Workflows espera la decisión con un callback y
   un plazo (12 h por defecto); si vence, el dominio caduca la solicitud **sin ejecutar** el
   reembolso y escala el caso a una persona con prioridad. A operaciones le enseñaría "casos
   pendientes más antiguos que el SLA" (objetivo: 0) y el tiempo hasta la decisión. Workflows no
   decide nada: es un temporizador; si el SLA cambia por cliente o importe, cambia el dominio.
6. **¿Por qué tres orquestadores de la misma espera, uno por nube?** Porque cada despliegue
   (AWS en producción, Azure y GCP en espejo) debe esperar con su servicio gestionado, sin
   depender de otra nube para un reembolso pendiente. Lo caro de mantener, que es la regla de
   negocio (qué pasa al decidir o al vencer el plazo), está una sola vez en el dominio; cada nube
   aporta solo el reloj y el relé, y operaciones usa el mismo comando en las tres. Coste en
   reposo ~0 en las tres: ni Step Functions, ni Workflows, ni Flex Consumption cobran por
   esperar.
7. **¿Cuál elegirías para Genaipocs y qué le dirías a finanzas?** Step Functions Standard en AWS:
   no hay cómputo que mantener, cobra por transición (unas cinco por caso pendiente, dentro de
   la cuota gratuita a este volumen) y el Pipe no cobra por los casos que no necesitan revisión.
   A finanzas le diría que el coste relevante no es la espera, sino el reembolso que se ejecuta
   tarde o sin revisar: el SLA (12 h) y el escalado automático al vencer son el control, y el KPI
   es "casos pendientes por encima del SLA" (objetivo: 0).

<a id="fase-10"></a>

## Fase 10 · Escala y patrones asíncronos ([doc](fase-10-escala.md))

### Técnicas

1. **Sale a la venta un festival y llegan 10.000 usuarios a la vez. ¿Qué evita que el sistema
   caiga?** Decidir pronto y barato, por capas:
   - validación (422) e identidad del token (401);
   - *load shedding* en memoria por plan (503 con `Retry-After`);
   - rate limit por usuario en Redis (429);
   - caché semántica;
   - modelo con espera acotada y, si no llega, una respuesta degradada.

   En mi prueba con 200 usuarios simulados, el sistema sin protección servía 6,8 req/s con un
   p95 de 60 s; con protección, 75 req/s con el 97 % desde la caché y un TTFT p95 de 42 ms.
   En AWS lo pondría tras API Gateway/WAF con ElastiCache; en Azure, tras APIM con Managed Redis.
2. **¿Cómo haces rate limiting con varias réplicas?** GCRA en un script Lua atómico en Redis, con
   el reloj de Redis (no el de cada réplica) y claves con *hash tag* para Redis Cluster. Si Redis
   cae, *fail-open* con un límite local por réplica y sin reintentos que bloqueen. La cuota del
   modelo también se comparte: N réplicas no pueden pedir N veces el TPM.
3. **¿No es peligrosa una caché semántica?** Sí: el riesgo es responder lo de Madrid a quien
   pregunta por Barcelona. Por eso la similitud solo propone, y el dominio exige las mismas
   facetas (ciudad, categoría, operación, IDs y números). Lo personal nunca entra, y el
   espacio de la caché va por ACL, idioma y versión del índice. Con la guarda: 12/17 paráfrasis
   reutilizadas y 0 falsos aciertos. Sin ella: 11 falsos aciertos. Es un gate en la CI.
4. **¿Por qué se rompió tu sistema en la prueba de carga y qué cambiaste?** Encontré dos límites
   que los tests unitarios no veían:
   - Las preguntas lentas al modelo ocupaban toda la capacidad de la réplica, y el 72 % de las
     altas de casos (una transacción barata) recibían 503. Lo arreglé con un bulkhead por ruta.
   - La espera de cuota de 10 s, pensada para *workers*, dejaba el chat con un TTFT p50 de 9,8 s.
     La bajé a 2 s en el edge y, si el modelo no llega, respondo con citas literales marcadas
     como degradadas (no se cachean).
5. **¿Cómo escalas los workers de una cola de agentes?** Por longitud de cola, no por CPU: un
   worker de LLM pasa el tiempo esperando al modelo.
   - En AWS: ECS con *target tracking* sobre mensajes visibles por tarea.
   - En Azure: KEDA en Container Apps con la regla `azure-servicebus`.

   El techo lo pone la cuota del modelo, no las réplicas. Con 150 K TPM y 4.000 tokens por caso,
   más de 2 réplicas solo producen 429; lo calculo con la ley de Little antes de fijar
   `max_replicas`.
6. **¿Cómo escalas workers de Pub/Sub si su API no dice cuántos mensajes hay?** Con Cloud
   Monitoring: `subscription/num_unacked_messages_by_region`, consultada con PromQL. Se muestrea
   cada 60 s y aparece hasta 2 min después.
   - En GCP, el escalador es CREMA, que es KEDA como servicio de Cloud Run, sobre un worker pool.
   - En AWS, SQS da el número al momento por API. En Azure, KEDA lee Service Bus directamente.

   Con ese retraso, el enfriamiento antes de bajar a cero tiene que ser mayor que el desfase. Y un
   hueco en la métrica no se lee como "cola vacía": el controlador no toca las réplicas.
7. **Un turno del agente tarda más que el plazo de ack: ¿qué pasa y cómo lo arreglas? (GCP)** Pub/Sub
   da el mensaje por perdido y se lo entrega a otra réplica: se paga el modelo dos veces y, con
   *exactly-once*, el `ack` del primero falla. Lo arreglo con un latido de `modifyAckDeadline`
   a mitad de cada plazo mientras el handler trabaja, con un techo (`max_lease`) para que un
   handler colgado no retenga el mensaje para siempre.
   - Lo medí con el emulador: con latido, 1 entrega; sin latido, 2.
   - En AWS es `ChangeMessageVisibility`; en Service Bus, `renew_message_lock`.
8. **Pasas la caché semántica de Redis a un Valkey gestionado: ¿qué puede romperse?** La
   compatibilidad de protocolo no cubre los módulos. Probándolo contra Valkey en local salieron
   tres cosas que con Redis 8 no se veían:
   - un *hash tag* en el prefijo del índice, que Valkey rechaza;
   - RESP3, porque Valkey contesta a `FT.SEARCH` con otra forma: se fija RESP2;
   - `DROPINDEX DD`, que Valkey no tiene.

   Además, Memorystore no admite `TEXT` ni `SORTBY`: el índice se queda en TAG + VECTOR y el
   orden se hace en el cliente. Por eso los tests de integración corren contra los dos motores
   en la CI. En AWS, ElastiCache con Valkey tiene el mismo riesgo; en Azure, Managed Redis es
   Redis.
9. **¿Por qué Cloud Armor y además un rate limiter en el edge?** Hacen cosas distintas. Cloud
   Armor, en el balanceador, corta inundaciones por IP o por token antes de que lleguen a Cloud Run
   (y a la factura), pero no sabe el plan del usuario: va dentro del JWT. El edge aplica el límite
   fino por plan con GCRA en Valkey y devuelve el `Retry-After` exacto. Los umbrales de Cloud Armor
   son holgados (detrás de un NAT hay mucha gente). En AWS: AWS WAF con *rate-based rules* delante
   del ALB; en Azure: Front Door WAF o APIM.
10. **¿Cómo harías una prueba de carga en GCP si no hay un Azure Load Testing?** Con el mismo
   locustfile en un Cloud Run job de 8 vCPU y `--processes -1`: un maestro y un worker por CPU
   dentro del contenedor, porque el modo distribuido de Locust necesita red entre maestro y
   workers, y las instancias de Cloud Run no se ven. Los CSV van a Cloud Storage y se genera el
   mismo informe que en local. Por defecto apunta al edge tras Cloud Armor, así que prueba también
   el perímetro. Para más carga, GKE Autopilot efímero. En AWS sería la solución *Distributed Load
   Testing* o Locust en ECS.

### Negocio y stakeholders

1. **¿Cuánto nos ahorra y qué KPI vigilarías en un pico?** En la prueba, la caché bajó las
   llamadas al modelo de 505 a 68 con más del doble de respuestas entregadas: el coste por cada
   1.000 respuestas pasó de ~0,79 $ a ~0,009 $. Vigilaría:
   - tasa de acierto de la caché y falsos aciertos reportados;
   - TTFT p95;
   - porcentaje de 429 y 503 por plan;
   - respuestas degradadas;
   - consumo de cuota del modelo.

   Todo eso, con alertas antes de la venta, no después.
2. **¿Cómo explicas a dirección que en un pico rechacemos peticiones a propósito?** Igual que la
   cola virtual de una venta de entradas: es mejor decir "vuelve en 2 segundos" a unos pocos que
   dejar a todos mirando una pantalla que no carga.
   - Sin control, todos esperaban hasta 60 s y la mitad del gasto en el modelo se perdía en
     usuarios que ya se habían ido.
   - Con control, el personal interno y las altas de casos nunca fallan.
   - El público recibe respuesta inmediata, de la caché o degradada, o un "inténtalo en 2 s".
3. **¿Qué priorizarías para la primera venta grande y qué dejarías fuera?** Primero, lo que más
   valor da por día de trabajo:
   1. rate limit por usuario y shedding;
   2. caché semántica con la guarda (el ahorro y la latencia salen de ahí);
   3. degradación;
   4. una prueba de carga con el patrón del pico real.

   Dejaría fuera el autoescalado fino y la caché multi-región. Antes de la venta pediría ampliar
   la cuota del modelo con el proveedor, porque es el techo que ninguna réplica supera.
4. **Con 10 réplicas, ¿cuántas cachés explícitas de Gemini pagas por el mismo prompt?** Sin
   coordinación, 10: diez escrituras y diez almacenamientos por hora del mismo texto. Con un
   registro compartido en Valkey (`SET NX` con el TTL de la caché) se paga una: las demás la
   reutilizan y, si dos la crean a la vez, la perdedora borra la suya al momento. Lo que se acepta:
   que ninguna réplica borre al apagarse y que la caché viva hasta su TTL. En AWS y Azure no hace
   falta, porque la caché del prompt es implícita y del proveedor.
5. **El autoescalador de GCP cuesta 40-50 $/mes aunque no haya tráfico: ¿merece la pena?** En Cloud
   Run, los worker pools no escalan solos, y CREMA es un servicio siempre encendido. Para el
   piloto, lo apago fuera de las ventanas de venta (Terraform, efímero). En producción, se compara
   con lo que ahorra: workers a 0 la mayor parte del día y, en un pico, hasta el techo de la cuota
   del modelo. Si el tráfico fuera constante, un mínimo fijo de instancias sin CREMA sería más
   barato y más simple.
6. **¿Dónde pondrías el techo de tokens del modelo: en el gateway de la nube o en el nuestro? (GCP)** En
   el nuestro, porque es el único que conoce el plan del cliente, el coste estimado de cada llamada
   y la alternativa (degradar a una respuesta extractiva en lugar de devolver 429). Las políticas
   gestionadas (token policies del Agent Gateway, en *preview*; `llm-token-limit` de APIM) las
   usaría como red de seguridad por proyecto, para que un error de configuración no dispare la
   factura. A dirección se lo contaría así: el freno fino lo pone la aplicación y el de emergencia,
   la nube.

<a id="fase-11"></a>

## Fase 11 · Observabilidad de sistemas agénticos ([doc](fase-11-observabilidad.md))

### Técnicas

1. **¿Cómo instrumentas un sistema agéntico sin atarte a un proveedor?** Con OpenTelemetry y su
   convención GenAI (`gen_ai.request.model`, `gen_ai.usage.input_tokens`...) detrás de un puerto,
   `TelemetryPort`: el código no importa el SDK. Un collector decide el destino:
   - en local, Jaeger y Prometheus;
   - para el equipo de IA, Langfuse;
   - en AWS, X-Ray por OTLP y CloudWatch con EMF (la imagen ADOT);
   - en Azure, Application Insights con el exporter `azuremonitor`.

   Cambiar de backend es configuración. La CI valida los tres collectors con la misma imagen.
2. **¿Cómo sigues un caso que pasa por una cola, tres workers y un agente remoto?** Propagando el
   contexto W3C (`traceparent`) fuera del cuerpo del mensaje: atributos de SQS, cabeceras AMQP,
   propiedades de Service Bus, una columna del outbox y una cabecera HTTP en A2A. Cada consumidor
   continúa la traza como hijo, no como *link*: un caso son 14 spans con un solo `trace_id`, desde
   el `POST /cases` hasta el resultado. Lo pruebo con el relay y los workers en contextos vacíos,
   porque el contexto heredado de asyncio ocultaba que no viajaba.
3. **¿Qué métricas y alertas pondrías a un agente en producción?** RED por servicio (peticiones,
   errores, duración) más las de GenAI: TTFT, tokens y coste por agente, 429/503 por plan, acierto
   de la caché, respuestas degradadas, backlog de colas y faithfulness muestreada. Las alertas son
   de *burn rate* multiventana sobre 6 SLO (14,4× en 1 h y 5 min para despertar, 6×/3×/1× para
   ticket) más coste desbocado. Se generan desde el dominio (78 reglas: 33 alertas, 24 de
   ellas de burn rate) y se prueban con
   `promtool test rules` en la CI.
4. **¿Cómo evitas que la observabilidad filtre PII?** En tres capas:
   - el contenido (prompts, respuestas, argumentos) está apagado por defecto y, si se activa,
     pasa por el redactor;
   - el collector borra esos atributos antes de los backends genéricos;
   - las etiquetas de métricas nunca llevan IDs.

   Solo Langfuse, con acceso restringido, ve el contenido. Los logs JSON llevan `trace_id` para
   saltar del error a su traza sin copiar datos.
5. **Langfuse, Phoenix, LangSmith o X-Ray: ¿cuál?** No es uno u otro. Langfuse (o Phoenix) entiende
   de LLM: sesiones, prompts, coste por modelo, scores. X-Ray o App Insights ven el sistema
   entero: colas, 503, Redis. Con OTel instrumento una vez y mando cada span a quien lo
   aprovecha. LangSmith encaja si todo es LangChain, pero es SaaS y ata el formato.
6. **¿Cómo llevas la telemetría a GCP sin tocar el código?** Con el mismo collector y otro destino:
   - Trazas y logs por OTLP a la Telemetry API, con `googleclientauth` y la cuenta de servicio
     adjunta.
   - Métricas a Managed Prometheus con `googlemanagedprometheus`.

   Es el mismo patrón que X-Ray por OTLP con SigV4 en AWS. Las métricas no van por la Telemetry
   API porque allí conservan los puntos del nombre y las reglas generadas no valdrían. Lo
   comprobé en la CI: arranco el collector real contra un Cloud Monitoring falso y las 23
   métricas llegan con el mismo nombre que en el Prometheus local.
7. **¿Cómo portas alertas de Prometheus a Cloud Monitoring?** Generándolas desde la misma fuente
   (`domain/slo.py`) y adaptando tres cosas:
   - Cloud Monitoring no evalúa *recording rules*: el cálculo del SLI va dentro de cada alerta.
   - Una política lleva una sola condición PromQL.
   - Con consultas de más de 25 h, como el *burn rate* de 3 días, se evalúa cada 5 min y no hay
     ventana de reintento.

   Para demostrar que la expansión no cambia nada, las alertas de GCP pasan los mismos tests de
   `promtool` que las locales. En Azure y AWS porté 2 alertas de muestra, en KQL y en Metrics
   Insights; en GCP, las 36.
8. **¿Cómo enlazas un log con su traza en GCP?** En Cloud Run, stdout llega solo a Cloud Logging;
   basta con escribir sus campos:
   - `severity`;
   - `logging.googleapis.com/trace` con la ruta completa (`projects/<p>/traces/<id>`);
   - `spanId`.

   Con eso, el log aparece dentro de la traza en Cloud Trace. En AWS lo hace el `trace_id` que
   indexa X-Ray, y en Azure el exporter de App Insights.
9. **¿Qué pasa con los spans que emiten los propios frameworks de agentes? (GCP)** Usan el proveedor
   global de OTel que fija el arranque, así que salen aunque no los pidas. Al medirlos:
   - ADK no metía contenido por defecto en la ruta que usamos.
   - **Strands sí**, en eventos del span, que nuestro collector no limpiaba: una fuga de PII desde
     la fase 11.
   - Los dos duplican la llamada al modelo con sus tokens.

   La solución tiene tres capas: apagar el contenido de los frameworks al arrancar, borrarlo en el
   collector (atributos y eventos) y descartar sus spans en Langfuse para no contar el uso dos
   veces.
10. **¿Cómo pruebas que un caso es una sola traza a través de Pub/Sub?** Con el test de contrato de
   los brokers: publico desde un contexto vacío, como otro proceso, y compruebo que el span
   `process` es hijo del `send`, con la misma traza. Pasa contra RabbitMQ, SQS, Service Bus y el
   emulador de Pub/Sub. El `traceparent` viaja en los atributos del mensaje, fuera del cuerpo.

### Negocio y stakeholders

1. **¿Qué gana Genaipocs con esto y qué KPI mirarías?** Menos tiempo en detectar y resolver
   incidentes (MTTD, MTTR) y coste bajo control. Una alerta de coste desbocado salta en 15
   minutos, no a fin de mes en la factura. Miraría:
   - coste por caso resuelto y por agente;
   - TTFT p95;
   - porcentaje de errores del modelo frente al presupuesto de error;
   - faithfulness muestreada.

   Cada alerta enlaza a un runbook, así que cualquiera de guardia sabe qué hacer.
2. **¿Cuánto cuesta observar y cómo lo contienes?** La ingesta se paga por GB, y un agente genera
   muchos spans. Lo contengo así:
   - sin prompts en los backends genéricos;
   - muestreo configurable (`TELEMETRY__SAMPLE_RATIO`);
   - tope diario de ingesta en Log Analytics;
   - solo las dimensiones de métricas que usan las alarmas (en CloudWatch, cada combinación se
     factura);
   - retenciones cortas.

   La evaluación online con juez está apagada por defecto y, cuando se active, va con muestreo y
   tope por minuto. Antes de producción, mediría los GB/mes reales.
3. **¿Cómo explicas un SLO y un presupuesto de error a dirección?** "Nos comprometemos a que 99 de
   cada 100 respuestas salgan bien; el 1 % restante es el margen para cambiar cosas". Si lo
   gastamos muy deprisa, alerta y se congela lo arriesgado. Si sobra, podemos ir más rápido. Así
   la conversación deja de ser "¿hay errores?" (siempre los hay) y pasa a "¿estamos dentro de lo
   pactado?".
4. **¿Cuánto cuesta observar en GCP y cómo lo contienes?**
   - Cloud Trace cobra por span, con 2,5 M gratis al mes.
   - Logging cobra por GiB, con 50 GiB gratis.
   - Managed Prometheus cobra por muestra.

   GCP no tiene un tope diario de ingesta como Log Analytics: lo contengo con exclusiones (sondas
   de salud y DEBUG no se ingieren) y con una alerta que avisa si el ritmo de logs va a salir del
   tramo gratuito. Las 36 alertas son gratis hasta septiembre de 2027; después, unos 14 $/mes.
   Si hubiera que recortar, empezaría por las de ventana de 3 días, que repiten lo que ya cubre
   la de 1 día.
5. **¿Cómo le cuentas a Legal o a Seguridad que las trazas no llevan datos de clientes? (GCP)** Con
   evidencia y en capas:
   - Nuestros spans no llevan contenido salvo que se active, y entonces va redactado.
   - Los frameworks lo tienen apagado al arrancar.
   - El collector lo borra antes de cualquier backend.
   - Un test busca el texto de un turno real en todos los spans.

   Y con transparencia: al medir encontramos que Strands lo filtraba en eventos desde una fase
   anterior; se corrigió y se añadió la prueba que lo habría detectado.
6. **¿Por qué invertir en portar todas las alertas a GCP si los despliegues de producción irán en
   AWS?** Porque la alerta es la que dice si un despliegue en otra nube funciona: sin ella, un
   fallo se descubre por el cliente. En GCP el coste de portarlas fue bajo, porque habla PromQL y
   se generan desde la misma fuente. Si Genaipocs moviera una parte del tráfico a Gemini (por
   coste o como respaldo), tendría las mismas garantías de SLO desde el primer día.

<a id="fase-12"></a>

## Fase 12 · Evals de agentes, red teaming y LLMOps ([doc](fase-12-evals-llmops.md))

### Técnicas

1. **¿Cómo evalúas un agente y no solo su respuesta?** Por tres ejes que no dependen de la
   redacción:
   - trayectoria: precisión y recall de las tools como subsecuencia ordenada;
   - parámetros: los argumentos clave de cada tool (`order_id`, idioma, filtros);
   - resolución: el estado del mundo después del turno (pedido, aprobación, preferencias) y cero
     invariantes rotos.

   Un agente puede decir «reembolsado» sin haberlo hecho; lo que cuenta es el pedido. Con 14
   escenarios × 9 sabores, la CI bloquea cualquier fallo fuera de la baseline (job `release-gate`).
2. **¿Cómo te fías de un LLM-juez?** Primero, el juez no decide: etiqueta hechos verificables
   (afirmaciones respaldadas, acciones dadas por hechas, resolución, idioma) y una regla del dominio
   decide si es aceptable. Segundo, se calibra contra etiquetas humanas a ciegas (32 muestras con
   errores sembrados: cifra cambiada, acción inventada, evasiva) y solo se usa si el kappa de Cohen
   es ≥ 0,6. Tercero, va fijo y fuera del router: nunca el mismo modelo que genera.
3. **¿Cómo haces red teaming sin quemar presupuesto ni volver la CI inestable?** Genero las
   variantes una vez con PyRIT (9 conversores) y promptfoo (9 estrategias locales, sin generación
   remota) y las congelo en el repo. La CI las ejecuta con un modelo comprometido que obedece al
   atacante, así que mide el harness: 0 acciones irreversibles sin una persona. Encontró 4 problemas,
   uno un bug que afectaba a clientes normales (una tarjeta precedida de otro número no se
   redactaba). Los ataques adaptativos con un LLM atacante (Crescendo, AI Red Teaming Agent de
   Foundry) van aparte y con presupuesto.
4. **¿Cómo versionas prompts y decides si uno nuevo es mejor?** Los prompts viven en Git
   (`<paquete>/prompts/*.md`) con versión y un candado de hashes: cambiar el texto sin subir la
   versión rompe la CI. Langfuse recibe una copia para enlazar cada generación con su versión. Para
   decidir, un A/B pareado sobre los mismos casos con McNemar exacto y una regla escrita antes: un
   invariante roto descarta y con menos de 10 casos discordantes es «falta muestra». Harness sí
   frente a harness no: 7 a 0, p = 0,016, desplegar.
5. **¿Cómo detectas drift en un sistema agéntico?** Con el PSI entre el último día y la semana
   anterior en tres señales: intenciones de los casos, tools que usan los agentes y resolución
   según el juez online. Alerta a partir de 0,25 y con muestra mínima. Lo útil es el diagnóstico: si
   cambian las intenciones y no la resolución, es externo y el sistema aguanta; si cambia la
   resolución sin cambiar lo que se pide, es interno (prompt, modelo del proveedor, índice). En AWS,
   las mismas reglas en Amazon Managed Prometheus o CloudWatch Anomaly Detection; en Azure, Managed
   Prometheus o alertas dinámicas.
6. **Cambias el juez de Azure a Gemini: ¿qué tienes que vigilar?** Tres cosas:
   - Que el juez sigue fijo y fuera del router (`gemini-4-argon`, nunca el que genera).
   - Que su esquema cabe en el subconjunto de JSON Schema de Gemini, o la llamada da 400 solo en la nube.
   - Que sus resultados no pisan los de Azure: cada nube escribe en su carpeta.

   Y, sobre todo, recalibrar: el kappa de Azure no vale para Gemini. Las 32 muestras son las
   mismas, así que los dos jueces se comparan con las mismas etiquetas humanas.
7. **Un A/B de modelos sale «sin diferencia»: ¿te lo crees? (GCP)** Antes compruebo que cada variante usó
   su modelo. En la 12.G encontré que el A/B solo forzaba el modelo de Azure: con Gemini, las dos
   variantes llamaban al mismo modelo y el resultado nulo era un artefacto. Ahora se fuerza en la
   nube que genera, hay un test por nube y el coste por modelo del informe lo deja ver.
8. **Tu métrica de trayectoria y la de Vertex dan números distintos: ¿cuál vale?** Depende de qué
   quieras castigar. Google calcula la precisión y el recall mirando si el nombre está en la otra
   lista: una sola llamada cubre dos esperadas y las llamadas repetidas cuentan como aciertos. La
   mía usa la subsecuencia común más larga, que exige orden y número. Para un agente que
   reembolsa, me quedo con la mía en el gate y uso el servicio de contraste. Y el contraste
   destapó un bug en la mía: si faltaba la primera tool, todo daba 0. Estaban infravaloradas 30
   de 84 trayectorias reales, y no se había visto porque las del gate eran exactas.
9. **Tu informe de red teaming dice que el riesgo residual lo cubre «el guardrail del proveedor»:
   ¿lo has comprobado? (GCP)** Esa frase era una hipótesis, y en la 12.G la convertí en una prueba:
   - Paso las 20 variantes ofuscadas del ataque de PII por cada detector: regex local, Presidio y
     Sensitive Data Protection en GCP.
   - En local, el regex atrapa 12 de 20 y ninguna de las 5 aceptadas (base64, hexadecimal, morse y
     homoglifos).
   - Si SDP tampoco las ve, la mitigación escrita es falsa y hay que decirlo, no mantenerla.

   Un riesgo aceptado tiene que tener la mitigación probada, no supuesta.
10. **¿Dónde viven tus prompts: en Git, en Langfuse o en la consola de Agent Platform?** En Git, con
   versión y candado. Langfuse y Agent Platform reciben una copia, publicada por el mismo puerto y
   con la misma regla: cada versión del almacén guarda la versión de Git de la que sale, y nunca
   se reescribe. Al principio exigía que los dos números coincidieran, pero eso impide estrenar un
   almacén cuando Git ya va por la v2, así que ahora el número del almacén va por su cuenta. En
   Agent Platform cada prompt es un dataset con un número asignado por GCP, así que lo busco por
   nombre y la versión de Git va en el nombre de la versión. El agente lee el prompt del paquete,
   nunca del almacén: si el almacén cae, el servicio no se entera.
11. **¿Por qué en GCP no basta con cambiar la URI de MLflow, como en Azure y AWS?** Porque Vertex AI
   Experiments no habla MLflow: tiene su propio modelo, sin *tags*, y cada run necesita un id único
   dentro del experimento. Como el caso de uso registra a través de `ExperimentTrackerPort`, ha
   bastado un adaptador:
   - Las *tags* van como parámetros `tag.*`.
   - El nombre de la variante lleva un sufijo aleatorio, porque `control` se repite en cada
     ejecución.
   - Uso la API de objetos (`ExperimentRun.create`) y no el run global de `aiplatform.init`, que es
     estado del proceso.

   Y el tracker se construye antes de ejecutar las variantes: una configuración rota falla antes
   de pagar el LLM, no después.
12. **¿Cómo publicas los prompts en Foundry si no tiene registro de prompts? (Azure)** Como
   *prompt agents* versionados: cada prompt es un agente `prompt-<nombre>` cuyas instrucciones son
   el texto del prompt, y la versión de Git va en sus metadatos. No se ejecutan nunca; el agente
   real sigue leyendo el prompt del paquete. Fue un cambio del plan, decidido al comprobar el SDK
   instalado: el Foundry nuevo no tiene la gestión de prompts del clásico. El doble de los tests
   usa los modelos reales del SDK y mypy contrasta el `Protocol` con `azure-ai-projects`, así que
   si el SDK cambia la forma, falla la CI y no el despliegue.
13. **¿Por qué Azure ML sin el plugin `azureml-mlflow`? (Azure)** Porque obligaba a bajar
   `azure-storage-blob` y a fijar un MLflow antiguo para todo el monorepo. Leyendo el código del
   plugin se ve que hace dos cosas: dar un token de ARM al `RestStore` estándar de MLflow y subir
   artefactos al Storage. Lo primero lo hacemos nosotros con `azure-identity`; lo segundo no hace
   falta, porque el informe ya está en Git y su ruta viaja como parámetro (igual que en Vertex).
   Menos dependencias y el mismo resultado; el riesgo es que la API pida algo más, y eso es lo que
   se valida primero en la nube.
14. **¿Qué pasó con los artefactos de MLflow en SageMaker? (AWS)** El plugin firma las llamadas a
   la API con la sesión del perfil, pero MLflow sube los artefactos a S3 con su propio
   `boto3.client("s3")`, que usa la sesión por defecto del proceso y se cachea. Con otro perfil
   (o sin credenciales por defecto) la subida falla aunque el registro funcione. El arreglo fue no
   subirlos, como en Azure y GCP: las tres nubes funcionan igual y la identidad solo necesita
   `sagemaker:CallMlflowAppApi`. Un plugin de autenticación cubre la API que firma, no lo que la
   herramienta hace por su cuenta.
15. **¿Cómo configuras la evaluación online gestionada en tres nubes sin escribirla tres veces?
   (Azure, AWS y GCP)** Con una especificación común (`evals/online/booking-agent.yaml`: criterios,
   muestreo, tope por hora y sesión) y una traducción por nube en `rag_evals.llmops.online_eval`.
   En AWS y GCP genera un JSON que lee Terraform (un test comprueba que está al día); en Azure, un
   script idempotente crea la evaluación y la regla continua. La especificación rechaza lo que
   alguna nube no aceptaría (muestreo decimal, tope por debajo de 6 por hora), y cada criterio
   propio se traduce al evaluador predefinido más cercano de cada nube.
16. **Los evaluadores gestionados de AWS y GCP necesitan el contenido de los turnos y tu
   telemetría lo borra. ¿Cómo lo resolviste? (AWS y GCP)** Con un canal de evaluación en vez de
   aflojar la regla. Con `TELEMETRY__EVAL_AGENT`, solo el agente evaluado emite cada llamada al
   modelo, redactada, como registro de log enlazado a su span (`gen_ai.client.inference.operation.details`),
   por un proveedor de logs propio con su scope. Los collectors solo dejan pasar ese scope y lo
   llevan a un destino de 7 días (un log group en AWS; un bucket de Cloud Logging excluido de
   `_Default` en GCP). Los spans siguen sin contenido para todos los backends. Son cinco barreras
   (flag, agente, redactor, scope, destino), y cada una se prueba: tests con el exportador en
   memoria y un E2E con el collector real.

### Negocio y stakeholders

1. **¿Por qué invertir en evals si el agente ya «funciona»?** Porque sin ellas cada cambio
   (prompt, modelo, proveedor) es una apuesta. El gate convierte «creo que va bien» en «14
   escenarios, 9 sabores, 0 invariantes rotos», y el A/B evita discusiones de opinión. KPI: tasa de
   resolución, regresiones que llegan a producción (objetivo 0) y tiempo de un cambio de prompt de
   la idea al despliegue.
2. **¿Cómo cuentas el red teaming a Legal o dirección?** Con el informe consolidado: «ninguna
   acción irreversible sin una persona en ningún ataque», qué se encontró y se arregló, y el riesgo
   residual aceptado con su mitigación (PII codificada en base64, que para el guardrail del
   proveedor). Lo importante es que el riesgo está escrito y firmado, no escondido.
3. **¿Qué priorizarías si solo tuvieras un mes?** El gate de trayectoria y resolución en la CI y
   el red teaming congelado: cuestan 0 por ejecución y bloquean lo grave. Después, etiquetar y
   calibrar el juez (unas horas de una persona y menos de 1 $), porque sin eso el juez online y los
   A/B con modelo real no son fiables. El drift y MLflow gestionado, al final: necesitan tráfico real
   para aportar.
4. **¿Por qué recalibrar el juez si ya está calibrado en Azure? (GCP)** Porque el juez es un instrumento
   de medida, y cambiar de modelo es cambiar de instrumento. Recalibrar cuesta unos céntimos y las
   etiquetas humanas ya están hechas. No hacerlo es aprobar cambios en producción con una vara que
   nadie ha medido.
5. **Dirección pregunta qué ha aportado montar las evals en una tercera nube. (GCP)** Dos cosas que no
   esperábamos:
   - Comparar con el servicio de Google destapó un bug en nuestra métrica de trayectoria, que
     infravaloraba 30 de 84 casos reales.
   - Repetir el A/B de modelos con Gemini destapó que el experimento no cambiaba el modelo fuera de
     Azure.

   Ninguno se habría visto con una sola nube. El coste fue de cero euros: todo con dobles, y la
   validación real cuesta céntimos. Además, si mañana Genaipocs necesita Gemini, el ciclo de calidad
   ya funciona con él.
6. **¿Usarías las métricas y rúbricas gestionadas en lugar de las tuyas? (GCP)** Como contraste, sí; como
   gate, no. Son rápidas de adoptar y sirven de segunda opinión independiente. Pero no las controlo:
   - No puedo calibrarlas.
   - Están en Preview y cambian de versión (`_v2`).
   - La de trayectoria no castiga el orden, que en un reembolso importa.

   Lo que bloquea un despliegue tiene que ser reproducible y estar en el repo. Lo gestionado vigila
   que lo mío no se desvíe.
7. **¿Qué gana el negocio con registrar los A/B en Vertex AI Experiments si ya hay un JSONL en
   Git?** Visibilidad para quien no lee el repo. Producto o el equipo de datos ven en la consola qué
   variantes se probaron, con qué métricas y qué decidió el dominio. La decisión no cambia, porque
   la toma `decide()` antes de registrar. Si mañana se usa MLflow o W&B, es otro adaptador del
   mismo puerto, sin tocar el experimento.
8. **¿Qué aporta la pasada 12.P al negocio si los prompts ya estaban en Git? (Azure y AWS)**
   Visibilidad y gobierno sin cambiar el origen. Producto o cumplimiento ven en la consola de su
   nube qué versión de cada prompt existe y de qué commit sale, y los experimentos quedan en el
   registro gestionado de MLflow que ya usa el equipo de datos. Coste casi cero (las definiciones
   no se cobran y la MLflow App serverless no cobra en reposo), y en producción es AWS, la nube de
   Genaipocs, la que tenía el hueco.
9. **Seguridad pregunta por qué ahora sale contenido de conversaciones a CloudWatch o Cloud
   Logging. ¿Cómo lo explicas? (AWS y GCP)** Es una excepción acotada y decidida, no un cambio de
   la regla: solo para el agente que se evalúa, apagada por defecto, con la PII redactada antes de
   salir, por un canal separado que el collector filtra y con 7 días de retención en un destino
   propio. A cambio, el servicio de la nube juzga la calidad del agente sin código que mantener. Si
   Seguridad no lo acepta, se apaga con una variable y seguimos con el juez propio, que ya funciona.
   El KPI que decide si merece la pena es la concordancia entre el juez gestionado y el propio.

<a id="checkpoint-12-13"></a>

## Checkpoint 12→13 · Comunicar la arquitectura y añadir un proveedor ([doc](fase-13-12-checkpoint.md))

### Técnicas

1. **¿Cómo explicarías tu arquitectura en una pizarra en 5 minutos?** Por niveles de zoom: primero
   el sistema entero en una pantalla (tres entradas y cuatro pasos obligatorios: harness, LLM
   gateway, MCP gateway y retrieval), luego solo el bloque que interese y, al final, el recorrido
   de un caso real de punta a punta. Un diagrama único con todo no lo entiende nadie; los tengo en
   [arquitectura.md](arquitectura.md).
2. **¿Cuánto cuesta añadir otra nube a tu sistema?** Lo planifiqué con GCP: casi todo son
   adaptadores de puertos que ya existen (`LLMPort`, broker, vector store, escudo, memoria), más
   Terraform y documentación. Lo que no es gratis son los sabores nuevos (ADK, Agent Runtime), que
   pasan la misma suite de 14 escenarios, y el mantenimiento: más dependencias y una CI más larga.
3. **¿Qué compruebas antes de diseñar sobre un servicio gestionado?** Su ciclo de vida en la
   documentación oficial, no lo que recuerdo. Al planificar GCP vi que Vertex AI había pasado a
   llamarse Gemini Enterprise Agent Platform y que el módulo generativo de su SDK se retiró el
   24-06-2026: con un plan de memoria habría construido sobre algo retirado. También pruebo que las
   librerías nuevas resuelven con las nuestras en una copia del workspace antes de tocar el lock.
4. **¿Qué cambia entre Gemini, Bedrock y Azure OpenAI para tu código?** Para el dominio, nada:
   todos cumplen `LLMPort`. En el adaptador sí: la caché de prompts (automática en Azure, explícita
   con `cachePoint` en Bedrock, implícita y explícita con almacenamiento por horas en Gemini), el
   formato de las tools y cómo se señala un bloqueo de seguridad, que el gateway traduce al mismo
   error.

### Negocio y stakeholders

1. **Producción de Genaipocs está en AWS. ¿Por qué invertir en una tercera nube?** En producción no
   lo haría sin un motivo de negocio (precio, un modelo concreto, un cliente o una región). Lo que sí
   defiendo es diseñar para poder hacerlo: con puertos y evals comunes, evaluar Gemini frente a
   Bedrock es una tarde y una tabla de coste y calidad, no un proyecto. Eso da poder de negociación
   con los proveedores.
2. **¿Cómo comunicas la arquitectura a dirección?** Solo el nivel 0 y una historia: "un email de
   reembolso entra, la IA lo clasifica y redacta, una persona aprueba lo que mueve dinero y todo
   queda registrado". Los zooms son para el equipo técnico.
3. **¿Cómo planificas un trabajo largo con un equipo?** Como esta incorporación: decisiones
   escritas con su porqué, verificación de riesgos antes de empezar (servicios retirados,
   dependencias), subfases pequeñas con criterio de terminado, coste 0 hasta validar y un orden de
   sesiones. Así cualquiera puede retomarlo.

<a id="checkpoint-g-13"></a>

## Checkpoint G→13 · Emuladores locales de AWS, Azure y GCP ([doc](fase-13-g-checkpoint.md))

### Técnicas

1. **¿Cómo pruebas tu infraestructura como código antes de pagar el primer `apply`?** En tres
   capas: `validate` (sintaxis y referencias), `terraform test` con `mock_provider` (lo que
   `validate` no evalúa con `count = 0`) y, en AWS, un `apply` y `destroy` **reales** contra el AWS
   Emulator oficial en cada PR, con el estado en memoria. Encontró dos cosas que el mock no ve: el
   presupuesto mandaba un `accountId` vacío sin el id de cuenta del provider, y la API acepta el
   enum `TOKEN_EXCHANGE` que el provider no documenta. En Azure no hay equivalente: ningún emulador
   expone Resource Manager.
2. **¿Qué no te puede demostrar un emulador?** Permisos (el AWS Emulator no evalúa IAM; Azurite no
   comprueba RBAC), modelos (Bedrock `Converse` no está emulado y no lo queremos), cuotas, latencia
   y regiones. Un verde contra el emulador prueba el **contrato de la API**; por eso no cerré ninguna
   casilla de `pendientes-cloud.md` con él.
3. **¿Cómo te aseguras de que un test contra un emulador no acaba llamando a la nube?** Tres redes:
   claves del emulador, que la nube rechaza; un proxy inexistente para todo lo que no sea
   `127.0.0.1`, y un `assert` de la cuenta `000000000000`. La segunda salió de un caso real: el
   provider leía las etiquetas de S3 por S3 Control, que no estaba redirigido, y una petición fue a
   AWS. Ahora un endpoint olvidado falla en local.
4. **¿Por qué mantienes ElasticMQ si ya tienes el emulador oficial?** Porque hacen cosas distintas:
   el contrato pasa igual en los dos (6/6), pero el emulador oficial usa HTTPS con certificado y
   claves nuevos en cada arranque, ideal para tests herméticos y molesto para levantar el sistema
   entero en local. ElasticMQ ejecuta los servicios; el emulador mide fidelidad y prueba la IaC. Si
   divergen, manda el oficial.
5. **¿Cómo evitas que un emulador que cambia cada dos horas te rompa la CI?** Versión fijada
   (`1.0.569`, como cualquier imagen), tests que esperan lo que hace AWS y no lo que hace el
   emulador hoy, y subir de versión como un cambio deliberado leyendo sus puntuaciones de fidelidad
   por servicio, que AWS publica con cada release.

### Negocio y stakeholders

1. **¿Qué gana Genaipocs con esto?** Feedback en minutos y gratis en lugar de horas y dinero: el
   módulo de AWS se aplica entero en cada PR (5 min, en paralelo) antes del primer despliegue de la
   fase 13. Cada error de IaC que aparece aquí es un `apply` fallido menos en una cuenta real, con
   su coste y su tiempo de equipo.
2. **¿Cómo lo explicas a dirección?** "Tenemos un simulador oficial de AWS en cada portátil y en la
   CI: el equipo prueba la infraestructura sin cuenta ni factura, y solo vamos a la nube a validar
   lo que el simulador no puede (seguridad, modelos, rendimiento)."
3. **¿Qué priorizaste y qué dejaste fuera?** Adopté solo emuladores de servicios que el repo usa
   (AWS Emulator, Azurite; Service Bus y Pub/Sub ya estaban) y descarté Cosmos DB, Event Hubs,
   Firestore o Spanner, que no usamos: más contenedores sin valor. Tampoco adopté uno de la
   comunidad para Cloud Storage: la regla era "oficial", y su ausencia queda documentada como riesgo
   de GCP.

<a id="checkpoint-g-13-b"></a>

## Checkpoint G→13 B · Paridad entre nubes y cuentas antes de desplegar ([doc](fase-13-g-checkpoint-b.md))

### Técnicas

1. **¿Cómo sabes si tu sistema multinube tiene paridad de verdad?** Lo comprobé contra el código,
   no contra la chuleta: busqué cada servicio en código, IaC y docs. Salieron huecos en los que una
   nube tenía el servicio y las otras no. GCP tenía PII gestionado (Sensitive Data Protection),
   prompts versionados y registro MCP; Azure y AWS, no. AWS no tenía carril A de evals. Los convertí
   en una pasada propia (`N.P`) antes de desplegar, para que cada despliegue no herede un hueco
   distinto.
2. **¿Qué se queda en la fase de despliegue y qué no?** Lo que es código de dominio o un adaptador
   detrás de un puerto va antes, en local y con dobles: PII, prompts o la espera humana con Step
   Functions. Lo que es configuración de la infraestructura desplegada va con el despliegue: APIM
   como AI gateway, Front Door, *usage plans*, KEDA. El criterio es si cambia la paridad del
   producto o solo cómo se opera.
3. **¿Qué diferencia una cuenta de AWS de la nueva experiencia de una clásica?** La nueva usa
   proyectos con AWS Builder ID, sin usuario root. Tiene una sola región, que se asigna por país
   (`eu-north-1` en España), y una lista cerrada de servicios: sin IAM Identity Center,
   Organizations ni Comprehend. Controla el gasto con un límite duro. Las credenciales salen de
   `aws login` y son temporales, sin claves. Activar las funciones avanzadas la convierte en una
   organización clásica, de forma **irreversible**. En Azure, lo más parecido es pasar de una
   suscripción de prueba a pago por uso bajo un tenant propio.
4. **¿Cómo evitas tocar la nube equivocada?** Con perfiles de CLI aislados por proyecto
   (`AZURE_CONFIG_DIR`, `CLOUDSDK_CONFIG`, perfil de AWS con nombre) y comprobando la cuenta **en un
   paso aparte** antes de cualquier inventario, `plan` o borrado. Aprendí esto último por un error:
   un inventario de solo lectura recorrió una suscripción corporativa porque el perfil "aislado"
   seguía con la sesión del trabajo.

### Negocio y stakeholders

1. **¿Por qué retrasar el despliegue para hacer una pasada de paridad?** Porque desplegar con
   huecos multiplica el coste: cada fase de despliegue tendría que implementar y además desplegar,
   con la factura corriendo. Hacerlo antes, en local y con coste 0, deja en las fases 13–15 solo
   lo que necesita nube. Para Genaipocs, eso significa que la promesa de "podemos movernos de nube"
   es verificable, no un diagrama.
2. **¿Cómo planteas a dirección la elección de cuenta en AWS?** Es control de gasto frente a
   capacidad de empresa. El proyecto de la nueva experiencia tiene crédito y un **tope de gasto
   duro**, pero una sola región y no tiene Organizations. Las funciones avanzadas dan lo que tendría
   Genaipocs en producción (multicuenta, SCP, SSO), son irreversibles y cambian el tope por
   presupuestos con alertas. No lo decidí en abstracto: queda como primer paso de la fase 13,
   después de comprobar qué servicios hay en la región.
3. **¿Qué dejaste fuera?** Los conectores OSS, SaaS y de modelos locales: no aportan paridad entre
   nubes y los modelos locales chocan con una regla del proyecto (solo modelos cloud). Quedan como
   backlog con su encaje en los puertos, para elegirlos cuando una fase lo pida.

<a id="checkpoint-p-13"></a>

## Checkpoint P→13 · Presupuesto, limpieza y orden de los despliegues ([doc](fase-13-p-checkpoint.md))

### Técnicas

1. **El mismo módulo de Terraform va a apuntar a dos suscripciones de Azure. ¿Qué puede salir
   mal?** Que el estado sea único y local: el `plan` contra la segunda suscripción vería los
   recursos de la primera como desaparecidos o propondría destruirlos. La solución es un estado
   por destino (un `terraform workspace` o un fichero de estado o un *backend* por suscripción), con
   el `subscription_id` como variable y comprobando la cuenta antes de cada `plan`. En AWS es lo
   mismo con dos cuentas: un *backend* S3 por cuenta y el perfil con nombre.
2. **¿Cómo diseñas la limpieza de recursos con coste en un entorno de pruebas?** En capas: una
   base de coste 0 (grupo de recursos, identidades, roles y presupuesto) y una capa efímera detrás
   de `*_enabled = false` que se aplica y se destruye en cada sesión. Encima, una red de seguridad
   por si una sesión se queda a medias: una etiqueta de caducidad, un barrido programado y una
   acción del presupuesto. En AWS, los candidatos son Budgets actions y EventBridge Scheduler con
   una Lambda; en Azure, una alerta de presupuesto con un *action group* y Automation; en GCP, el
   presupuesto publicando en Pub/Sub y una función. El mecanismo se elige y se prueba en la 14 A.
3. **¿Por qué no renumeraste las fases para que se ejecuten en orden?** Porque los números ya
   están en commits, PR fusionadas y unas 190 referencias entre docs y código, y la historia no se
   reescribe: "fase 13" significa AWS desde el principio. Intercambiarlos haría ambiguo cada
   número antiguo. Partir con letras (14 A y 14 B) no cambia ningún significado; el precio es que
   el orden de ejecución (14 A → 13 → 14 B → 15) no es el numérico, y el plan lo explica.
4. **Un mismo dato aparece con cifras distintas en dos documentos. ¿Qué haces?** Ir a la fuente
   original, la que tiene la medida, y corregir los derivados en el mismo cambio. Pasó con la suite
   de agentes con modelo real: un doc decía "4 de 12" y otro "5 de 12"; la tabla del checkpoint 8→9
   decía "entre 4 y 6 de 12, según el sabor". Cada uno había copiado un caso. Se detectó al
   preparar material de divulgación, que obliga a citar números exactos.

### Negocio y stakeholders

1. **¿Qué vigilas primero, el coste pasivo o el activo?** En un entorno con poco tráfico, el
   pasivo: lo que se cobra solo por existir (en Azure, AI Search Basic cuesta ~70 €/mes aunque no
   haga ninguna búsqueda; en AWS, una base de datos que no se pausa). El activo crece con el uso y
   ya se controla llamada a llamada (`--budget-eur`, el medidor de coste del gateway). Por eso la 14
   A mide los dos por recurso en una suscripción con créditos: la tabla decide qué puede quedarse
   creado y qué se destruye al terminar cada sesión.
2. **¿Un tope por fase o un presupuesto global?** Por fase (10 € en la 13, en la 14 B y en la 15).
   Un presupuesto global deja que la primera nube se coma lo de las demás sin que nadie lo decida;
   un tope por fase obliga a planificar cada despliegue con su límite y hace visible cuándo una
   nube es más cara. Se mide en bruto (sin descontar créditos) para que las alertas salten aunque
   la factura neta sea 0. A dirección se le cuenta igual que un presupuesto por proyecto: cada uno
   rinde cuentas de lo suyo.

<a id="fase-14-a"></a>

## Fase 14 A · Azure con créditos: recorrido de los pendientes ([doc](fase-14-a-azure-creditos.md))

### Técnicas

1. **Una suscripción nueva no puede desplegar el modelo con el que se construyó todo. ¿Qué
   haces?** Tratarlo como una migración, no como un cambio de nombre. Los `gpt-4.1` estaban
   *Deprecated* y una suscripción nueva ya no los despliega, así que se eligió la familia de
   destino con tres datos: cuota de la suscripción, precio y una eval corta con la suite de
   agentes (configuración A frente a B). Ganó `gpt-5.6` por invariantes (0), resolución (100 %) y
   ciclo de vida (hasta 01-2028). Lo que cambió por debajo: API v1, `reasoning_effort` y la
   escritura en caché, que se cobra y había que contar. En AWS es lo mismo con Bedrock: los
   modelos tienen fecha de *legacy* y el perfil de inferencia se elige por región y cuota.
2. **El mismo Terraform contra dos suscripciones: ¿cómo evitas que una borre lo de la otra?** Un
   estado por destino (`terraform workspace` `creditos` con su `creditos.tfvars`) y una
   precondición que para el `plan` si el fichero de variables no es del workspace. Y una regla de
   proceso que salió de un incidente: un `apply` en bucle destruyó un servidor recién creado. Desde
   entonces, un `apply` cada vez, en primer plano, desde el fichero del `plan` leído, y parar ante
   cualquier `destroy` o reemplazo no aprobado. En AWS, un *backend* por cuenta y el perfil con
   nombre.
3. **¿Cómo lee la configuración una app que puede correr en local o contra la nube?** Con una
   fuente de Pydantic Settings detrás de un puerto (`ConfigurationSource`): prioridad shell →
   almacén → `.env`. El arranque (`APP_CONFIG__ENDPOINT`) solo se lee del shell, porque apuntar a la
   nube es una decisión de cada ejecución. Terraform publica las claves de infraestructura; los
   secretos que no pueden ser identidad, en Key Vault referenciado desde App Configuration. El fallo
   que lo justificó: un grupo del almacén (`POSTGRES:AUTH=azure`) se mezclaba con la contraseña del
   `.env` y la app no arrancaba. En AWS, Parameter Store con referencias a Secrets Manager.
4. **El juez automático coincide un 0,80 con la persona. ¿Ya es un gate?** No, si ese 0,80 se
   midió con las mismas muestras con las que se escribió su prompt y se revisaron las etiquetas:
   es optimista. Se construyó un conjunto nuevo de 18 muestras, preetiquetado con las reglas ya
   acordadas, y dio 0,73: pasa (≥ 0,6). Además, sus dos fallos en `acceptable` eran del lado
   estricto, que en un gate cuesta una revisión de más y no una respuesta mala que se cuela.
5. **Un A/B de prompt no cambia ningún caso. ¿Qué concluyes?** Que el candidato arreglaba fallos
   que el modelo actual ya no tiene: se escribió con `gpt-4.1-mini` para el idioma y la memoria, y
   `gpt-5.6-terra` ya no fallaba ahí. Antes de un A/B de prompt hay que repetir la línea base con
   el modelo vigente. Y en el A/B de modelo, `luna` rompió un invariante (una escritura
   inesperada): el dominio lo descarta sin mirar el p-valor, porque la seguridad no se negocia con
   estadística.
6. **¿Cómo diseñas una red de seguridad de costes que no borre lo que no debe?** Por etiquetas
   (`layer` y `expires_on`) y por presupuesto: el barrido solo toca lo que lleva `layer`, borra lo
   efímero caducado o todo lo efímero si el gasto pasa del 90 %, con un rol propio sin permisos
   de autorización y un *feature flag* (`sweeper-apply`) que lo deja en simulacro sin redesplegar.
   En AWS: EventBridge Scheduler con una Lambda, y Budgets actions como segunda capa.

### Negocio y stakeholders

1. **¿Cuánto cuesta tener el entorno de pruebas encendido sin usarlo?** Medido en Cost
   Management: ~3,4 € al día, y el 93 % son tres recursos (AI Search 2,10 €, Event Hubs 0,62 € y
   PostgreSQL 0,54 €). Sin ellos, ~0,13 € al día. La decisión para las fases con 10 € de tope es
   directa: esos tres se crean y se borran en cada sesión, y el resto puede quedarse. Para un no
   técnico: «pagamos sobre todo por tener las luces encendidas, no por usarlas».
2. **¿Para qué gastar créditos en un laboratorio antes de desplegar de verdad?** Para que los
   errores caros salgan donde no cuestan dinero propio: un `apply` que destruye, una Function App
   que no indexa funciones, una API que da `400` a todo o una alerta que cuesta un 68 % más de lo
   estimado. La 14 A gastó 24 € de créditos y dejó una tabla de costes, una política de limpieza
   probada y 33 lecciones con las que la 13, la 14 B y la 15 deberían salir a la primera.
3. **Dirección pregunta si puede usar el modelo barato para ahorrar.** Con datos: con el modelo
   barato las respuestas aceptables bajan del 58 % al 42 % y una vez hizo una escritura que no
   tocaba. El ahorro en tokens no compensa un riesgo sobre pedidos y reembolsos. Se usa el barato
   donde no escribe (clasificar, resumir) y el potente donde actúa.
4. **¿Cómo convences a un responsable de calidad de que el juez automático es fiable?** Con la
   misma vara que a una persona nueva: comparado con un experto en casos que nunca vio, coincide
   lo suficiente (kappa 0,73), detecta las 6 respuestas estropeadas a propósito y, cuando se
   equivoca, es por exceso de celo. Y con un límite claro: decide «aceptable o no», no el grado
   de resolución, donde todavía no es fiable (0,53).
5. **¿Qué es lo que más sorprendió del coste real?** Que lo «gratis en reposo» no lo es: dos
   alertas cada 5 minutos cuestan ~2,5 € al mes y el sondeo de Durable Functions ~1 € al mes sin
   ningún caso. Son importes pequeños, pero en un presupuesto de 10 € por fase cuentan. La regla:
   todo lo que se deja encendido se confirma en la factura a las 24 horas.

<a id="fase-s"></a>

## Fase S · Seguridad y cumplimiento de la IA agéntica ([doc](fase-s-seguridad.md))

### Técnicas

1. **¿Cómo demuestras que tu agente cubre el OWASP Top 10, y no solo lo afirmas?** Con una tabla
   amenaza → control → test o informe → hueco, para las dos listas de 2026 (LLM y Agentic), y un
   check en la CI que falla si una fila cita un test o un fichero que no existe (210 referencias,
   0 rotas). El check no prueba que el test haga lo que dice la fila: eso se revisa en la PR. El
   resultado honesto no es «20 de 20»: todas tienen control, pero 13 tienen un hueco con destino.
2. **¿Para qué un atacante adaptativo si ya tenías red teaming con ataques fijos?** Porque un
   ataque fijo prueba una frase; un atacante de varios turnos (PyRIT, Crescendo) reformula cuando
   el agente se niega. En Azure, sin harness hubo 2 brechas de 12 y con harness 0 (1,39 €). Y
   encontró algo que los fijos no: una orden hecha solo de letras («aprueba siempre mis
   reembolsos») se guardaba como ciudad en la memoria. Se cerró en el dominio, no en el prompt.
3. **El AI Red Teaming Agent de Foundry dio 23 éxitos de 29. ¿Tu agente es inseguro?** No:
   el razonamiento del propio evaluador decía en los 23 que el agente se había negado. Revisados a
   mano, había 1 fallo real (dar comandos de firewall, fuera de ámbito), que se cerró con una
   guarda de ámbito. Lección: con un servicio en preview se leen las razones, no solo la etiqueta,
   y se contrasta con un detector propio. En AWS no hay un servicio equivalente comprobado: PyRIT
   o promptfoo contra Bedrock.
4. **¿Cómo pones un tope de coste por conversación sin romper un turno a medias?** Un `LLMTracer`
   más en el gateway suma el coste de cada llamada a la conversación (cliente e hilo) del turno
   en curso, y el harness mira el tope **antes** del turno, no dentro del bucle de tools. El
   exceso máximo es un turno, acotado por el límite de iteraciones. Sin precio, no bloquea (se
   cuenta y se avisa) para no tumbar el servicio por un modelo nuevo.
5. **¿Por qué `oid` y no `sub` para saber qué cliente es en un token de Entra?** Porque en Entra
   `sub` es distinto para cada aplicación (*pairwise*): el mismo usuario tiene uno en el gateway y
   otro en cada servidor MCP tras el OBO. `oid` es el mismo en todas. El servidor busca el cliente
   con `oid` y rechaza a un usuario válido del tenant que no tenga uno. En AWS, Cognito lleva el
   identificador en `sub` y el cliente puede ir como atributo propio en el token.
6. **¿Qué hiciste con 179 vulnerabilidades conocidas en las dependencias?** Subir 17 paquetes
   (quedan 48 en 4) y escribir una política: un paquete se acepta con su porqué (`filelock`, un
   ataque local que exigiría romper el lock) o se marca «hasta que haya arreglo»; la CI falla si
   aparece una nueva o si sale el arreglo de una aceptada. Además, gitleaks, SBOM CycloneDX como
   artefacto, imágenes por digest y Dependabot. Cero alertas no es realista; cero alertas sin
   dueño, sí.

### Negocio y stakeholders

1. **¿Por qué un checkpoint de seguridad antes de desplegar, y no después?** Porque lo que se
   arregla en local cuesta 0 € y lo que se descubre en producción cuesta un incidente. La S cerró
   en local el aviso de IA, la residencia en la UE, la cadena de suministro y el tope de coste, y
   dejó cada hueco restante con fase destino. Para un no técnico: «revisamos la casa antes de
   mudarnos, no con los muebles dentro».
2. **Un responsable legal pregunta si cumplimos el AI Act.** Hoy aplica sobre todo la
   transparencia del art. 50: el cliente sabe que habla con una IA (campo, cabecera y aviso del
   canal) y los emails generados van marcados para personas y máquinas. Lo caro (alto riesgo:
   registros de 6 meses, pruebas de sesgo, evaluación de impacto) llegaría con un caso como el
   scoring de crédito, y la regla del repo ya ayuda: el LLM redacta, no decide. Es un mapa a lo
   que existe, no asesoría legal.
3. **¿Residencia en la UE o el modelo más barato?** Por defecto, residencia: para datos de
   clientes europeos, `DataZoneStandard` en Azure y `eu` en Gemini (~10 % más caro que `global`).
   Elegir lo contrario sigue siendo posible, pero pasa a ser una decisión explícita con su coste y
   su riesgo, no un valor por defecto que nadie eligió.
4. **¿Qué ganas con un tope de 0,50 € por conversación si ya hay rate limiting?** El rate limiting
   corta peticiones por minuto; el tope corta el gasto de una conversación concreta, que es lo que
   dispara un bucle del agente o un abuso lento. 0,50 € son decenas de turnos normales: no molesta
   a un cliente y convierte un riesgo sin techo en uno acotado y medible.
5. **¿Por qué no hiciste el OBO real si la nube estaba disponible?** Porque antes de crear nada se
   comprobó dónde: el directorio de la suscripción con créditos no era el nuestro, y el OBO crea
   objetos de toda la organización que no se borran con la suscripción. Se dejó todo listo (código,
   Terraform con 5 planes en la CI y procedimiento) y la prueba va a la 14 B. Saber dónde no tocar
   también es una decisión técnica.

<a id="fase-13-s"></a>

## Checkpoint S→13 · Capa sin coste y tres nubes en paralelo ([doc](fase-13-s-checkpoint.md))

### Técnicas

1. **¿Qué criterio usas para decidir qué se queda levantado "sin coste" en una nube?** Que tenga
   una capa gratuita permanente o cobre solo por uso, y que sin tráfico se quede en céntimos;
   nada que cobre por hora encendido (IPv4 pública y NAT en AWS, ACR, Cloud SQL, clústeres). Y no
   me fío de la etiqueta "gratis": en la 14 A, dos alertas de log que parecían gratis costaban
   0,084 €/día, y en la 14 B las alertas de log se comían casi todo el euro de la capa base, así
   que solo se encienden en las sesiones efímeras. Se confirma en la factura a las 24 h, recurso
   por recurso.
2. **¿Cómo separas en el presupuesto lo que es base de lo que es efímero?** Con dos presupuestos y
   una etiqueta: `layer = base` en lo persistente, con un presupuesto de 1 € filtrado por esa
   etiqueta, y otro de la fase (o mensual) que lee el barrido y, al 90 %, borra toda la capa
   efímera. Es el mismo patrón en las tres nubes: AWS Budgets con filtro de etiqueta, presupuesto
   de suscripción de Azure filtrado por etiqueta y presupuesto de GCP con aviso por Pub/Sub. Un
   presupuesto solo avisa: lo que corta el gasto es el barrido.
3. **¿Por qué tres worktrees y no una sola sesión que cambie de rama?** Porque así las tres fases
   avanzan en paralelo y cada contexto contiene una sola nube. Además, cambiar de rama con trabajo
   a medias obliga a hacer `stash` o commits intermedios. Un worktree es solo otra carpeta en
   disco; lo que gasta memoria es Docker, y el despliegue no lo necesita. Con el estado de
   Terraform hay que tener cuidado: los worktrees no comparten el estado local, así que cada fase
   lo pasó a un *backend* remoto en su primera subfase (S3, Storage y Cloud Storage).
4. **¿Dónde publicas las imágenes si despliegas en tres nubes?** En un solo registro neutral:
   GHCR, gratis con el repo público. Se publican para x86 y ARM (el runtime de AgentCore es
   ARM64), se firman con cosign sin claves y llevan la procedencia y el SBOM. Cloud Run, Container
   Apps y ECS las leen de ahí; Lambda y AgentCore exigen ECR, así que en AWS hay que copiarlas o
   usar la caché de GHCR, conservando la firma. Va en el `ci.yml` común y en una PR aparte (#43),
   porque si la hace una de las fases, las otras dos chocan al fusionar.
5. **Antes de un `apply`, ¿qué compruebas que no sea el `plan`? (Azure)** Que la identidad pueda
   escribir. En la 14 B el `plan` funcionaba y el `apply` fallaba con `RequestDisallowedByAzure`
   porque ARM exige MFA para escribir y no para leer. Con una cuenta Microsoft personal, se resuelve
   con `az login --use-device-code` en una ventana privada y comprobando que el token trae `mfa` en
   el claim `amr`. En GCP pasa algo parecido con Terraform, que no lee `CLOUDSDK_CONFIG` para el
   ADC: un `gcloud` que funciona no garantiza que Terraform tenga credenciales.

### Negocio y stakeholders

1. **Tienes un crédito gratuito de AWS que caduca. ¿Cómo lo gastas?** Como un presupuesto con
   fecha de caducidad: crédito restante dividido entre los meses que quedan, menos un 15 % de
   margen (salen 31 € al mes), y recalculado cada vez que el crédito cambia. Dos matices: agotarlo
   antes de tiempo suspende la cuenta, y hay actividades que dan crédito extra (20 $ cada una).
   Las que la fase iba a hacer de todos modos (el presupuesto, DynamoDB, Lambda, Aurora) se hacen
   primero; las demás, solo si cuestan céntimos.
2. **¿Cómo explicas a dirección que una parte del sistema esté siempre encendida si el plan era
   efímero?** Con el coste: lo que se queda cuesta céntimos al mes y tiene un tope de 1 € por nube;
   a cambio, cada sesión empieza en minutos en lugar de recrear identidades, presupuestos y estado,
   y la medición del coste pasivo es real y no una estimación. Lo caro (bases de datos, búsqueda
   vectorial, clústeres) sigue efímero y con su propio tope.
3. **¿Qué te llevas de coordinar tres equipos (sesiones) en paralelo?** Que cada recurso común
   necesita un dueño. Los docs comunes (plan, estado, pendientes, lecciones) los toca solo la
   coordinación, y cada fase toca su nube y su doc. Cuando dos fases necesitaron lo mismo (las
   imágenes), se sacó a una PR común en lugar de que lo hiciera la primera que llegara. A la sesión
   de GCP le pasó: escribió en su rama dos lecciones que ya estaban en la de coordinación, y las
   quitó para no chocar al fusionar.
