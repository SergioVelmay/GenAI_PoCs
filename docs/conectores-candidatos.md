# Conectores candidatos y pasada de paridad

Origen: investigación de Sergio del 23-11-2026 sobre conectores (servicios gestionados, librerías y
herramientas) que el repo aún no tiene. En el checkpoint G→13 B (27-11-2026) se contrastó cada uno
con el repo y se decidió una **pasada de paridad (P)** antes de los despliegues: las fases 13, 14 y
15 deben partir de las **tres nubes iguales**.

Leyenda: **Puerto** = puerto del core donde entraría como adaptador. **Esfuerzo**: S (una tarde),
M (una subfase), L (una fase).

## 1. Cómo se comprobó

Búsqueda de cada servicio en el código, la IaC y los docs (`rg` sin `docs/` ni `*.md` para el
código). **Ninguno de los servicios de nube de este documento estaba implementado** el 27-11-2026;
la pasada P (28-11 a 07-12-2026) implementó los que en la [sección 2](#pasada-p) están marcados
como hechos. Entonces, donde aparecían en el código era solo en comentarios de equivalencias (`infra/terraform/gcp/workflows.tf`,
`infra/terraform/gcp/edge_armor.tf`, `infra/terraform/gcp/model_armor.tf`,
`adapters/redis_rate_limit.py`, `adapters/experiment_trackers.py`...). Matices:

- **APIM** existe como **MCP gateway** (fase 6.4, `apim_enabled`), no como AI gateway delante de
  Azure OpenAI.
- **AWS** detecta PII dentro del escudo (Bedrock Guardrails, `sensitive_information_policy_config`
  en `infra/terraform/aws/guardrails.tf`), pero no como detector de `GUARDRAILS__PII`, que
  admitía `regex`, `presidio` y `gcp` (Sensitive Data Protection). Desde la 8.P, también `azure`
  (Azure Language) y `aws` (Comprehend).
- **Eventarc** solo se usa como disparador del workflow de revisión humana (9.G5).
- **GCP** ya usa el *layout parser* dentro de Agent Search (4.G), pero no un parser gestionado
  antes del troceo propio.

<a id="pasada-p"></a>

## 2. Pasada de paridad (P)

Misma mecánica que la pasada GCP: subfases `N.P1`, `N.P2`... por fase (`feat: fase 8.P1 - ...`),
una rama y una PR por fase (`fase/<N>-p`), código y Terraform con dobles en local y coste 0 (regla
5), sección "Paridad (pasada N.P)" en el doc de la fase, preguntas en `preguntas-y-respuestas.md` y lo
real en `pendientes-cloud.md`. Al iniciar cada `N.P` se comprueban la API instalada y el estado del
servicio (GA o preview) antes de proponer las subfases.

**Estado: pasada completa** (07-12-2026). Nueve pasadas, 2.P a 9.P y 12.P (PR #19 a #29), en el
índice del README como `P.2`…`P.12`. Lo que queda por validar en la nube está en
[pendientes-cloud.md](pendientes-cloud.md#validacion-pasada-p), y lo que necesita el despliegue, en
el apartado "Heredado" de las fases 13–15 del [plan](plan-fases.md).

### 2.1 Huecos de paridad (compromiso)

Una nube lo tiene implementado y las otras no.

| Pasada | Ya implementado | Falta | Puerto | Esfuerzo |
|---|---|---|---|---|
| 5.P | Carril A de evals en Azure (Foundry Evaluation) y GCP (Gen AI Evaluation Service) | **Bedrock Evaluations** (AWS). Antes asignado a la fase 13: se adelanta aquí (**hecho** en la 5.P, 28-11-2026: [fase 5 · 10](fase-5-evals.md#10-paridad-pasada-5p)) | Juez y evals de `rag_evals` | M |
| 6.P | Registro de servidores MCP en GCP (Agent Registry, 6.G) | **API Center** (Azure) y **AWS Agent Registry** (GA el 31-08-2026; comprobado al iniciar la 6.P). **Hecho** en la 6.P (29-11-2026: [fase 6 · 10](fase-6-tools-mcp.md#10-paridad-pasada-6p)) | Terraform + registros desde los contratos | S |
| 7.P | Memoria gestionada en AWS (AgentCore Memory) y GCP (Memory Bank) | **Memoria de Foundry** (Azure, preview). **Hecho** en la 7.P (30-11-2026: [fase 7 · 11](fase-7-agentes.md#11-paridad-pasada-7p)), con escritura directa y una fábrica de memoria para las tres nubes | Memoria del agente (`adapters/agentcore_memory.py`, `adapters/memory_bank.py`) | S–M |
| 8.P | PII gestionado en GCP (Sensitive Data Protection) | **Azure AI Language (PII)** y **Amazon Comprehend (PII)** en `GUARDRAILS__PII`. **Hecho** en la 8.P (06-12-2026: [fase 8 · 10](fase-8-harness.md#10-paridad-pasada-8p)), con el suelo de patrones unido a los tres detectores de nube | Detector de PII (`harness/pii.py`) | S c/u |
| 9.P | Espera humana con plazo en GCP (Workflows con `await_callback`, 9.G5) | **Step Functions** (`.waitForTaskToken` + `TimeoutSeconds`) y **Durable Functions** (`WaitForExternalEvent` + temporizador). Estaba en "Ideas aparcadas". **Hecho** en la 9.P (06-12-2026: [fase 9 · 8](fase-9-multiagente.md#8-paridad-pasada-9p)), con su Terraform (Flex Consumption sin claves) y una consola de operaciones común a las tres nubes | `ReviewHandler`, `CaseReviewService` (ya comunes) | M c/u |
| 12.P | Prompts versionados en Langfuse y Agent Platform (12.G4) | **Prompts de Foundry** y **Bedrock Prompt Management**. **Hecho** en la 12.P (07-12-2026: [fase 12 · 8](fase-12-evals-llmops.md#8-paridad-pasada-12p)); en Foundry, como *prompt agents* versionados (no tiene registro de prompts) | `PromptStorePort` | S c/u |
| 12.P | Experimentos en MLflow local y Vertex AI Experiments | **MLflow gestionado de SageMaker y de Azure ML**. **Hecho** en la 12.P3 y la 12.P4 (MLflow App serverless y Azure ML sin plugin, con su Terraform) | `ExperimentTrackerPort` | S–M |

### 2.2 Ampliaciones de las tres nubes (se deciden al iniciar cada `N.P`)

Ninguna nube las tiene. Entran en la pasada de su fase, después de los huecos de 2.1, con su
equivalente en las otras dos nubes (o la constatación de que no existe).

| Pasada | Candidato | Por qué | Puerto | Esfuerzo |
|---|---|---|---|---|
| 2.P | **Bedrock Intelligent Prompt Routing** y su equivalente en Azure y GCP (**hecho** en la 2.P, 28-11-2026: [fase 2 · 11](fase-2-modelos.md#11-paridad-pasada-2p)) | Router gestionado frente al routing propio del gateway | `LLMPort` / gateway | M |
| 3.P | **Parsing gestionado**: Document Intelligence / Content Understanding, Textract / Bedrock Data Automation, Document AI / Layout Parser de RAG Engine (**hecho** en la 3.P1–3.P3, 07-12-2026: [fase 3 · 8](fase-3-comparativa.md#8-paridad-pasada-3p); `prebuilt-layout` F0, BDA por la API síncrona y Layout Parser en `eu`, con caché de parseo y troceo de tablas) | PDF, Office y tablas antes del troceo | Indexador | M |
| 3.P | **Event Grid · EventBridge · ~~Eventarc~~ notificación de Cloud Storage** para "documento publicado" (cambio del 07-12-2026: Eventarc entrega por *push* y el worker consume por *pull*; la notificación a Pub/Sub es el equivalente de Event Grid → Service Bus y EventBridge → SQS; **hecho** en la 3.P4–3.P5, con la acción `sync` y E2E en el AWS Emulator) | Eventos sin cola propia frente al contrato de brokers | Indexador / brokers | M |
| 3.P | **Event Hubs** (tiene emulador oficial, inventariado en el G→13). **Hecho** en la 3.P6–3.P7 con `confluent-kafka`: un adaptador para Event Hubs, MSK Serverless y GCP Managed Kafka, sin claves (OAUTHBEARER) y con relectura | Log tipo Kafka en vez de cola | Contrato de brokers | M |
| 4.P | **Cosmos DB for NoSQL con vectores** (su emulador admite índices vectoriales). En la 4.P4–4.P5, con full-text e híbrida (RRF); DocumentDB y Firestore se documentan como equivalentes de solo vector, sin adaptador (decisión del 07-12-2026). **Hecho** (07-12-2026: [fase 4 · Paridad](fase-4-retrieval.md#paridad-pasada-4p); emulador vNext con candado de EULA, solo vector en local) | Vectores de Azure en local | `VectorStorePort` + `RetrievalPort` | M |
| 4.P | **pgvector gestionado con DiskANN** (Azure Flexible Server) / **AlloyDB ScaNN** / Aurora. En la 4.P1–4.P3; la 4.P1 destapó que AWS no tenía carril B en `services/retrieval` (`PgRetrieval` lo cubre). **Hecho** (07-12-2026: [fase 4 · Paridad](fase-4-retrieval.md#paridad-pasada-4p); híbrida en SQL, la mejor del local con MRR 0,981) | El mismo `PgVectorStore` en las versiones gestionadas | `VectorStorePort` + `RetrievalPort` | S–M |
| ~~4.P~~ | ~~**GraphRAG** con Neptune Analytics (Bedrock KB) y Spanner Graph~~ → [fase 16+](plan-fases.md#fase-16--extras) (07-12-2026: coste por horas y sin equivalente gestionado en Azure) | RAG sobre grafo para preguntas de relación | `RetrievalPort` | L |
| 6.P | **AgentCore Policy (Cedar)** y su equivalente en Azure y GCP (**hecho** en la 6.P2) | Política por tool y por argumento en el gateway. El ejemplo "reembolso < 200" no cabe: `request_refund` no lleva importe (está en la BD) y sigue siendo regla de dominio; la política usa argumentos, scopes y claims (decisión del 28-11-2026) | `mcp_gateway.tf` + tests | M |
| 6.P | **AgentCore Identity con OAuth saliente** y su equivalente (**hecho** en la 6.P3: credential manager de APIM y Agent Identity 3LO) | Tools que llaman a APIs de terceros en nombre del usuario | MCP gateway | M |
| 7.P | ~~Bedrock Agents (clásico)~~ → **AgentCore harness** (**hecho** en la 7.P3 y la 7.P4: sabor `agentcore_harness` y Terraform; cambio del 29-11-2026: Bedrock Agents está en modo mantenimiento desde el 30-07-2026 y no admite cuentas nuevas; el harness es su sustituto GA). Equivalentes: Foundry Agent Service (sabor `foundry`) y la Managed Agents API de GCP (Pre-GA, aparcada) | Agente definido por configuración con tools en el cliente (*return of control*); contraste con Foundry Agent Service | `AgentRuntime` | M |
| 12.P | **AgentCore Evaluations** y su equivalente (**hecho** en la 12.P5 y la 12.P6: evaluación continua de Foundry y Online Monitors desde una especificación común, más el canal de evaluación) | Evaluación online por muestreo de trazas | Evals de agentes | M |
| 12.P | **AI Red Teaming Agent** de Foundry y su equivalente (**no entra**: solo existe en Azure; sigue en los pendientes de la fase 12) | Red teaming gestionado frente a promptfoo y PyRIT | `rag_evals.redteam` | M |

### 2.3 Se quedan en las fases de despliegue

Son configuración de la infraestructura desplegada, sin código de dominio nuevo: se hacen al
desplegar y no rompen la paridad.

| Fase | Servicios |
|---|---|
| 13 (AWS) | *Usage plans* de API Gateway, AgentCore Observability, KEDA en EKS, CDK, SAM local |
| 14 (Azure) | APIM como AI gateway (`llm-token-limit`, caché semántica), Front Door + WAF, Foundry Tracing, KEDA en AKS, Bicep, Functions Core Tools, Microsoft MCP Gateway (proxy MCP en AKS) |
| 15 (GCP) | AlloyDB como base de datos del despliegue (su Terraform y `PgRetrieval` existen desde la 4.P), KEDA en GKE, Infrastructure Manager (Terraform gestionado con el mismo módulo) |

Sigue aparcado: el sabor `managedagents` (Managed Agents API de GCP, Pre-GA; ver
[plan](plan-fases.md#ideas-aparcadas-sin-fase-asignada)).

## 3. Backlog sin compromiso (OSS, SaaS y locales)

No entra en la pasada. Sirve para elegir contrastes cuando una fase lo pida.

> **Regla 4** ("solo modelos cloud; Docker en local solo ejecuta infraestructura"): los candidatos
> con modelos locales (Ollama, Docker Model Runner, Foundry Local, clasificadores de seguridad y
> rerankers en local) chocan con ella. Si se quieren, antes hay que decidirlo como cambio de plan
> (p. ej., un perfil `local-models` opcional y fuera de la CI).

| Capa | Candidatos |
|---|---|
| LLM gateway (`LLMPort`) | Proveedores por API directa (OpenAI, Anthropic, Mistral, xAI, DeepSeek), OpenRouter, gateways de terceros (Envoy AI Gateway, agentgateway, Kong AI Gateway, Portkey OSS); vLLM ya está en la fase 16+ |
| MCP gateway e identidad | Keycloak como IdP OAuth real en local, Docker MCP Gateway, agentgateway, IBM ContextForge |
| Agentes (`AgentRuntime`) | OpenAI Agents SDK, Claude Agent SDK, Pydantic AI, CrewAI, smolagents |
| Multi-agente y asíncrono | Temporal, Dapr Agents / Workflows, Kafka / Redpanda como cuarto broker |
| Indexación | Docling, MarkItDown, Unstructured; embeddings de Cohere o Voyage |
| Retrieval y vectores | Qdrant, Weaviate, Milvus, OpenSearch en local, LightRAG; rerank de Voyage o Cohere por API |
| Harness y guardrails | Llama Guard / Prompt Guard, gpt-oss-safeguard / Qwen3Guard (encajan en el "clasificador razonador" aparcado), NeMo Guardrails, Guardrails AI, Lakera Guard |
| Edge y escala | Garnet y Dragonfly como backends compatibles con Redis, k6 frente a Locust |
| Observabilidad (`TelemetryPort`) | Arize Phoenix, Comet Opik, Grafana Tempo + Loki, Aspire Dashboard, OpenLIT / OpenLLMetry, Datadog LLM Observability, LangSmith |
| Evals y LLMOps | garak, Inspect AI, Evidently |
| Despliegue e IaC | OpenTofu, Pulumi (Python), kind / k3d, Argo CD / Flux |
| Otras nubes | OCI Generative AI, watsonx.ai, Databricks Mosaic AI, Snowflake Cortex, Workers AI: otro adaptador de `LLMPort` (y a veces de `VectorStorePort`), sin prioridad |

Las afirmaciones sobre terceros (licencias, compras de empresas, fechas de GA) no se han verificado
en este checkpoint: se comprueban con fuentes oficiales al elegir un candidato.

<a id="mismo-modelo"></a>

## 4. Mismo modelo por otra nube (extra, sacado de la 2.P)

Estaba en las ampliaciones de la 2.P ("Claude en Agent Platform, Mistral en Bedrock"). El
28-11-2026 Sergio lo saca de la pasada: primero se quiere medir cómo cambia el comportamiento
**con** el cambio de proveedor de cada nube (OpenAI en Azure; Anthropic y Amazon Nova en AWS; Gemini
en GCP), que es lo que ya hace el gateway. Pasa a la [fase 16+](plan-fases.md#fase-16--extras).

**Idea:** hoy el fallback cambia de modelo (gpt-4.1-mini → Claude Haiku → Gemini) y con él el
comportamiento (prompts y evals calibrados para otro modelo). Con el mismo modelo en otra nube, la
caída de una región no cambia la conducta del asistente.

Verificación del 28-11-2026 (para retomarlo, comprobarla de nuevo):

| Opción | Disponibilidad | Consecuencia |
|---|---|---|
| **Claude Haiku 5.5** en las tres | Bedrock con perfil `eu.`; Agent Platform con `eu` (+10 %) o `global`; Foundry solo Global Standard o Data Zone de EE. UU. (**sin zona UE**) | La mejor candidata. Un fallback a Azure sacaría datos de la UE: cadena `aws → gcp` y Azure opcional |
| Claude Haiku 4.5 | *Legacy* para Anthropic; Agent Platform lo retira el 28-02-2027 | Descartada |
| Mistral Large 3 | Bedrock (región UE dudosa) y Foundry; en Agent Platform no está claro | Solo documental |
| gpt-oss-120b | Las tres, pero en la UE solo Bedrock | Alternativa abierta |

Implicaría un adaptador `AnthropicLLM` (SDK `anthropic`, hoy no instalado: Claude en Foundry va por
la Messages API y en Agent Platform no lo sirve `google-genai`) y una cadena de fallback por familia.

<a id="modelos-de-decision"></a>

## 5. Modelos de decisión (*System One*) · extra en observación

Investigado el 28-11-2026 a petición de Sergio. Categoría nueva (septiembre–noviembre de 2026),
todavía inmadura: se documenta para decidir dónde encajaría y se retoma en la
[fase 16+](plan-fases.md#fase-16--extras).

### 5.1 Qué son

Modelos **discriminativos**, no generativos (el "Sistema 1", rápido e intuitivo, de Kahneman; un LLM
que razona token a token sería el "Sistema 2"). Reciben un `state` (texto o JSON) y un mapa de
preguntas cerradas, y devuelven **probabilidades calibradas** en una sola pasada, sin texto:

| Tipo | Pregunta | Devuelve |
|---|---|---|
| `noul` | Sí/no | Probabilidad de "sí" |
| `choice` | Una de N opciones (hasta 255) | La elegida y la probabilidad de cada una |
| `score` | Nivel en una escala ordenada (rúbrica) | Nivel ponderado y probabilidad por nivel |

"Calibrada" significa que un 0,8 acierta ~80 % de las veces: permite poner **umbrales** (actuar,
abstenerse o escalar a una persona). La salida no se cobra (solo la entrada, ~0,04–0,10 $/M) y la
latencia anunciada es de 100–500 ms. No puede devolver nada fuera del esquema, pero **sí puede
equivocarse**, y un texto inyectado en el `state` puede torcer la respuesta.

### 5.2 Estado por proveedor (28-11-2026)

| Proveedor | Modelo | Estado | ¿Cumple la regla 4 (solo modelos de las tres nubes)? |
|---|---|---|---|
| Azure | **Microsoft-Decision-1.1** (Foundry) | GA desde el 17-11-2026 (la 1, en preview desde el 09-10-2026); 0,042 $/M de entrada | Sí |
| GCP | **Gemini Decision 1** (Decisions API) | 11-11-2026, solo en la Gemini Developer API (`v1beta`); en Agent Platform, "pronto", sin fecha | No, hasta que llegue a Agent Platform (regiones, residencia, IAM) |
| AWS | **Sin modelo propio** | AWS documenta (04-11-2026) Jev o **Strands Decider** (abierto, 2B, desplegado en AgentCore Runtime) como filtro barato de AgentCore Evaluations | Solo con Strands Decider desplegado en AgentCore Runtime |
| Terceros | **Jev** (pionero, 09-2026) y **Decisions API** de OpenAI (GA el 22-10-2026) | SaaS fuera de las tres nubes | No |

**Por qué no está maduro:** dos meses de vida; las cifras son del propio fabricante y se
contradicen (Microsoft anuncia 85 ms y un benchmark independiente midió 459 ms y lo puso detrás de
Jev); Gemini Decision está en `v1beta` y fuera de Agent Platform; AWS no tiene modelo propio.
**Condición para retomarlo:** Gemini Decision en Agent Platform y una opción gestionada (o Strands
Decider medido) en AWS, para hacerlo con paridad.

### 5.3 Dónde encajaría en Genaipocs

Detrás de un puerto nuevo, **`DecisionPort`** (preguntas tipadas → probabilidades), con adaptadores
por nube y uno simulado para los tests. Los **umbrales los fija el dominio**: un "modelo de
decisión" no toma decisiones de negocio (regla 6); clasifica con una probabilidad y el código
determinista decide qué hacer con ella.

| Dónde (fase) | Qué haría | Justificación | Prioridad |
|---|---|---|---|
| Routing del gateway (2) | `DecisionClassifier`: "¿necesita el modelo potente?" (`noul` + umbral), junto a `HeuristicClassifier` y `LLMClassifier` | En Azure el router LLM duplicaba llamadas (+42 % de coste) sin enrutar mejor ([fase 2](fase-2-modelos.md#resultados-en-azure-18-10-2026)); uno de decisión cuesta una fracción y da una probabilidad con la que ajustar el umbral. Tercera vía frente a los routers gestionados de la 2.P | Alta |
| Triaje (2 y 9) | Intención (`choice`) y urgencia (`score`) en `support_triage` y en el agente de Triaje | Hoy, *structured outputs* con reintentos; con probabilidad baja, a revisión humana (`CaseReviewService`) | Alta |
| Evals (5 y 12) | Juez barato de primer filtro; lo dudoso, al juez LLM | Patrón que propone AWS; abarata la evaluación online por muestreo y la calibración se mide contra las etiquetas humanas de la 12.G | Media |
| Guardrails (8) | Clasificador de entrada (fuera de tema, intento de *jailbreak*) | Es el "clasificador de seguridad" aparcado; riesgo: lo atacado es el propio `state` | Media |
| Retrieval y contexto (4 y 7) | ¿Es relevante este fragmento? (`noul`); qué tool usar (`choice`) | Contraste con el reranker y con el *grading* tipo CRAG | Baja |
| Escala (10) | ¿Vale la respuesta cacheada para esta pregunta? (`noul`) | Valida los aciertos de la caché semántica sin un LLM | Baja |

Buenas prácticas que publican los fabricantes: una pregunta por concepto (nada de "¿es urgente y de
cliente?"; dos `noul` combinados en código), el `score` sirve para ordenar y poner umbrales, no como
medida exacta, y los umbrales se fijan con ejemplos etiquetados del tráfico propio.
