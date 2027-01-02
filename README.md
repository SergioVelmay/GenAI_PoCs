# GenAI_PoCs · Sistemas agénticos GenAI en Azure, AWS y GCP

**Español** · [English](README.en.md)

Pruebas de concepto didácticas que recorren el stack completo de un sistema agéntico de producción:
SQL transaccional, capa de modelos con gateway, indexación event-driven, RAG híbrido, evals, tool
calling y MCP, agentes en varios frameworks y harness de guardrails. Todo en **Azure, AWS y GCP**, y cada pieza en hasta **tres carriles
comparables** con el mismo dataset y las mismas evals.

Caso de uso: **Genaipocs**, un marketplace global de experiencias y eventos (~300 M de usuarios) con
agentes para usuarios internos (operaciones, soporte, partners) y para el público.

## Arquitectura

```mermaid
flowchart LR
  U[Cliente / operador] --> AG["booking_agent<br/>(10 sabores)"]
  PUB[Público] --> EDGE["edge_api<br/>admisión · caché · SSE"]
  EM[Emails] --> EDGE
  EDGE -->|"POST /cases"| OR["orchestrator<br/>triaje → especialistas<br/>(LangGraph · MAF · ADK · cola · A2A)"]
  EDGE --> RET
  OR --> H
  AG --> H["harness<br/>guardrails · HITL · validación"]
  H --> GW["LLM gateway<br/>routing · fallback · coste"]
  GW --> AZ[Azure OpenAI]
  GW --> BR[Bedrock]
  GW --> GE[Gemini]
  H --> MCPG["MCP gateway"] --> MCP["MCP: catalog · ticketing · refunds"]
  MCP --> API["ticketing_api"] --> PG[(PostgreSQL)]
  H --> RET["retrieval<br/>híbrido · rerank · citas"] --> VS[(pgvector · AI Search · S3 Vectors · Agent Retrieval)]
  SRC[Documentos] --> Q[[RabbitMQ · SQS · Service Bus · Pub/Sub]] --> IDX[indexer] --> VS
  EV["evals<br/>RAG · agentes · ataques"] -.->|"gate CI"| AG
```

Zoom por bloques (modelos, RAG, MCP, agente y harness, multi-agente, escala, observabilidad,
evals, despliegue) y el recorrido de un caso de punta a punta: [arquitectura.md](docs/arquitectura.md).

| Carril | Qué es | Ejemplos |
|---|---|---|
| **A. Gestionado** | El servicio de la nube hace el trabajo | Foundry Agent Service, Foundry IQ, Bedrock Knowledge Bases, AgentCore, Prompt Shields, Bedrock Guardrails, RAG Engine, Agent Search, Agent Runtime, Model Armor |
| **B. SDK nativo** | Código propio sobre los SDK | `openai`, `azure-search-documents`, `boto3` (Converse, S3 Vectors), `google-genai`, `google-cloud-*`, gateway y bucle de tools propios |
| **C. Framework** | Un framework de agentes/RAG | LlamaIndex, LangGraph, Microsoft Agent Framework, Strands, ADK, LiteLLM, RAGAS, DeepEval |

## Estructura

```text
packages/
  genaipocs_core/   dominio, casos de uso, puertos y adaptadores (Clean Architecture) + migraciones
  harness/         validación, autocorrección, guardrails, SQL seguro, PII, aprobación humana
services/
  ticketing_api/   API transaccional (FastAPI)
  indexer/         ingesta event-driven (productor + workers + DLQ)
  retrieval/       servicio RAG (híbrido, filtros, rerank, citas)
  mcp_servers/     servidores MCP (FastMCP) y MCP gateway
  support_agent/   agente mínimo sobre MCP
  booking_agent/   el mismo agente en 10 sabores
  orchestrator/    multi-agente: triaje y especialistas (LangGraph, MAF, ADK, cola, A2A)
  edge_api/        puerta pública: admisión, rate limit, caché semántica y SSE
evals/             golden datasets, evals de RAG, de agentes, multi-agente y tests de ataque
infra/             Terraform (aws, azure, gcp), SQL de benchmark, config de emuladores
scripts/           datos sintéticos, carga, benchmarks, aprovisionamiento (dry-run por defecto)
docs/              un documento por fase, pendientes y lecciones aprendidas
```

## Arranque rápido (local, sin coste)

Requisitos: Python 3.12, [uv](https://docs.astral.sh/uv/), Docker Desktop y Git.

```powershell
uv sync --all-packages
Copy-Item .env.example .env                      # y rellenar las contraseñas locales
docker compose up -d                             # PostgreSQL + pgvector y RabbitMQ
uv run alembic -c packages/genaipocs_core/alembic.ini upgrade head
uv run python scripts/generate_synthetic_data.py --scale small
uv run python scripts/load_seed.py --truncate

uv run ruff check . ; uv run mypy ; uv run pytest    # calidad (lo mismo que la CI)
uv run python -m rag_evals.retrieval_eval            # evals de retrieval (coste 0)
uv run python -m rag_evals.attacks --check           # tests de ataque del harness (coste 0)
uv run python -m rag_evals.multiagent --check        # evals multi-agente (coste 0)
uv run python -m rag_evals.redteam.report            # informe de red teaming (coste 0)
```

Perfiles opcionales de Docker: `observability` (Langfuse), `sqs` (ElasticMQ), `servicebus`
(emulador), `pubsub` (emulador de Pub/Sub), `aws` (AWS Emulator oficial en `127.0.0.1:9297`: SQS,
S3, S3 Vectors y Terraform de AWS), `azure` (Azurite, Blob Storage), `mcp` (servidores MCP), `agents`
(especialistas A2A), `scale` (Redis 8, Valkey y workers autoescalables de la fase 10) y `telemetry`
(collector de OpenTelemetry, Jaeger, Prometheus y Grafana de la fase 11). Todo lo que usa modelos o nube es explícito y tiene coste:
ver [pendientes con coste](docs/pendientes-cloud.md).

## Fases

| Fase | Tema | Estado | Doc |
|---|---|---|---|
| 0 | Cimientos: monorepo uv, Clean Architecture, entorno local, datos sintéticos, CI | ✅ | [fase-0](docs/fase-0-cimientos.md) |
| 1 | SQL avanzado (PostgreSQL, Alembic, índices, concurrencia) + `ticketing_api` | ✅ | [fase-1](docs/fase-1-sql.md) |
| 2 | Capa de modelos: Azure OpenAI, Bedrock y Gemini, LLM gateway, routing, prompt caching, coste | ✅* | [fase-2](docs/fase-2-modelos.md) |
| 3 | Indexación event-driven en 3 carriles × 3 nubes | ✅* | [fase-3](docs/fase-3-comparativa.md) |
| 4 | Retrieval avanzado: híbrido, filtros, reranking, query rewriting, citas | ✅* | [fase-4](docs/fase-4-retrieval.md) |
| 5 | Evals de RAG: golden dataset, métricas, RAGAS/DeepEval, gate en CI | ✅* | [fase-5](docs/fase-5-evals.md) |
| 6 | Tool calling manual, servidores MCP, OAuth y MCP gateway | ✅* | [fase-6](docs/fase-6-tools-mcp.md) |
| 7 | Un agente en 10 sabores (LangGraph, LlamaIndex, MAF, Strands, ADK, Foundry, AgentCore, Agent Runtime, AgentCore harness...) | ✅* | [fase-7](docs/fase-7-agentes.md) |
| 8 | Agentic harness: validación, SQL seguro, PII, prompt injection, human-in-the-loop | ✅* | [fase-8](docs/fase-8-harness.md) |
| 8→9 | Checkpoint: CI, documentación, desarrollo con IA y validación en Azure de las fases 2–8 | ✅ | [checkpoint](docs/fase-9-8-checkpoint.md) |
| 9 | Orquestación multi-agente (LangGraph, MAF, ADK, cola), A2A y evals de los cuatro motores | ✅* | [fase-9](docs/fase-9-multiagente.md) |
| 10 | Escala: rate limiting, caché semántica, streaming, outbox, autoescalado por cola y pruebas de carga (Redis y Valkey) | ✅* | [fase-10](docs/fase-10-escala.md) |
| 11 | Observabilidad: OpenTelemetry GenAI, propagación por colas y A2A, SLO y alertas como código, Langfuse, App Insights, X-Ray y Cloud Trace | ✅* | [fase-11](docs/fase-11-observabilidad.md) |
| 12 | Evals de agentes (trayectoria, LLM-juez, Gen AI Evaluation Service de contraste), red teaming con PyRIT y promptfoo, prompts versionados, A/B con MLflow y Vertex AI Experiments, y drift | ✅* | [fase-12](docs/fase-12-evals-llmops.md) |
| 12→G | Checkpoint: glosario, arquitectura por niveles y plan para añadir GCP | ✅ | [checkpoint](docs/fase-13-12-checkpoint.md) |
| G.0 | GCP · Cimientos: dependencias, Terraform de GCP y emulador de Pub/Sub (en la fase 1, GCP es solo documental) | ✅* | [0.G](docs/fase-0-cimientos.md#7-gcp-pasada-0g) · [plan GCP](docs/fase-13-12-checkpoint.md#plan-gcp) |
| G.2 | GCP · Modelos: Gemini en el gateway (*thought signatures*), fallback entre tres nubes, caché implícita y explícita | ✅* | [2.G](docs/fase-2-modelos.md#10-gcp-pasada-2g) |
| G.3 | GCP · Indexación: Pub/Sub en el contrato de brokers, embeddings de Gemini, Agent Retrieval y RAG Engine con un corpus por ACL | ✅* | [3.G](docs/fase-3-comparativa.md#7-gcp-pasada-3g) |
| G.4 | GCP · Retrieval: híbrida en Agent Retrieval con la Ranking API, RAG Engine y Agent Search con citas verificadas | ✅* | [4.G](docs/fase-4-retrieval.md#gcp-pasada-4g) |
| G.5 | GCP · Evals de RAG: juez Gemini, Gen AI Evaluation Service y fidelidad de RAG Engine y Agent Search | ✅* | [5.G](docs/fase-5-evals.md#8-gcp-pasada-5g) |
| G.6 | GCP · Tools y MCP: tools con Gemini, token por servidor con `signJwt` e Identity Platform, Agent Gateway + Agent Registry y Apigee | ✅* | [6.G](docs/fase-6-tools-mcp.md#9-gcp-pasada-6g) |
| G.7 | GCP · Agentes: firmas de Gemini en todos los sabores, sabores `adk` y `agentplatform`, Sessions y Memory Bank, Agent Identity | ✅* | [7.G](docs/fase-7-agentes.md#10-gcp-pasada-7g) |
| G.8 | GCP · Harness: Model Armor como escudo que falla cerrado, PII con Sensitive Data Protection, plantillas y *floor setting* en Terraform | ✅* | [8.G](docs/fase-8-harness.md#9-gcp-pasada-8g) |
| G.9 | GCP · Multi-agente: ADK como cuarto motor, Pub/Sub con *exactly-once*, A2A con ID tokens en Cloud Run y espera humana en Workflows | ✅* | [9.G](docs/fase-9-multiagente.md#7-gcp-pasada-9g) |
| G.10 | GCP · Escala: backlog de Pub/Sub con PromQL, caché semántica y GCRA en Memorystore for Valkey, worker pools con CREMA, Cloud Armor | ✅* | [10.G](docs/fase-10-escala.md#7-gcp-pasada-10g) |
| G.11 | GCP · Observabilidad: Telemetry API y Managed Prometheus, 36 alertas PromQL generadas desde los SLO, logs enlazados con Cloud Trace | ✅* | [11.G](docs/fase-11-observabilidad.md#7-gcp-pasada-11g) |
| G.12 | GCP · Evals de agentes y LLMOps: juez Gemini, Evaluation Service de contraste, promptfoo con atacante LLM, prompts en Agent Platform, Vertex AI Experiments | ✅* | [12.G](docs/fase-12-evals-llmops.md#7-gcp-pasada-12g) |
| G→P A | Checkpoint: emuladores locales oficiales (AWS Emulator con el Terraform de AWS aplicado en la CI, Azurite, Service Bus fijado en 2.0.1; Pub/Sub ya estaba) | ✅ | [checkpoint](docs/fase-13-g-checkpoint.md) |
| G→P B | Checkpoint B: índice por pasada GCP, conectores contrastados con el repo, pasada de paridad en el plan y cuentas de las tres nubes revisadas | ✅ | [checkpoint](docs/fase-13-g-checkpoint-b.md) |
| P.2 | Paridad · Modelos: router gestionado en las tres nubes (en AWS, con Nova: el router de Bedrock no admite Claude) | ✅* | [2.P](docs/fase-2-modelos.md#11-paridad-pasada-2p) · [pasada P](docs/conectores-candidatos.md#pasada-p) |
| P.3 | Paridad · Indexación: *claim-check* con S3, Blob y Cloud Storage, parsing gestionado (Document Intelligence, Bedrock Data Automation, Document AI), eventos "documento publicado" y log tipo Kafka (Event Hubs, MSK, Managed Kafka) | ✅* | [3.P](docs/fase-3-comparativa.md#8-paridad-pasada-3p) |
| P.4 | Paridad · Retrieval: híbrida dentro de PostgreSQL gestionado (Aurora, Flexible Server, AlloyDB; HNSW, DiskANN, ScaNN) y Cosmos DB for NoSQL, con las mismas evals | ✅* | [4.P](docs/fase-4-retrieval.md#paridad-pasada-4p) |
| P.5 | Paridad · Evals de RAG: Bedrock Evaluations como carril A de AWS | ✅* | [5.P](docs/fase-5-evals.md#10-paridad-pasada-5p) |
| P.6 | Paridad · Tools y MCP: registro MCP (API Center y AWS Agent Registry), política por tool y argumento, y OAuth saliente con AgentCore Identity, APIM y Agent Identity | ✅* | [6.P](docs/fase-6-tools-mcp.md#10-paridad-pasada-6p) |
| P.7 | Paridad · Agentes: memoria de Foundry y sabor AgentCore harness (sustituye a Bedrock Agents, en mantenimiento) | ✅* | [7.P](docs/fase-7-agentes.md#11-paridad-pasada-7p) |
| P.8 | Paridad · Harness: PII con Azure Language y Amazon Comprehend, siempre sobre los patrones con checksum | ✅* | [8.P](docs/fase-8-harness.md#10-paridad-pasada-8p) |
| P.9 | Paridad · Multi-agente: espera humana con plazo en Step Functions y Durable Functions, y consola de operaciones común | ✅* | [9.P](docs/fase-9-multiagente.md#8-paridad-pasada-9p) |
| P.12 | Paridad · LLMOps: Bedrock Prompt Management, prompts de Foundry, MLflow gestionado (SageMaker y Azure ML), evaluación online gestionada y canal de evaluación | ✅* | [12.P](docs/fase-12-evals-llmops.md#8-paridad-pasada-12p) |
| P→13 | Checkpoint: índice por pasada, plan alineado tras la pasada P, fase 14 partida en A y B, y presupuesto y limpieza de los despliegues | ✅ | [checkpoint](docs/fase-13-p-checkpoint.md) |
| 14 A | Azure con créditos (va antes de la 13): pendientes de Azure validados, modelos `gpt-5.6`, coste pasivo y activo de cada recurso (Cost Management), red de seguridad de costes, levantar de nuevo lo borrado, App Configuration + Key Vault, y juez de agentes calibrado como gate | ✅* | [14 A](docs/fase-14-a-azure-creditos.md) |
| S | Seguridad y cumplimiento (checkpoint antes de la 13): modelo de amenazas OWASP LLM 2026 y Agentic 2026 comprobado en la CI, AI Act, RGPD y DORA, identidad del agente, inventario criptográfico, atacante adaptativo con PyRIT y Foundry, y huecos baratos cerrados (art. 50, residencia en la UE, cadena de suministro, tope por conversación) | ✅* | [S](docs/fase-s-seguridad.md) |
| S→13 | Checkpoint: capa sin coste persistente en las tres nubes (1 € por nube y periodo de facturación), las fases 13, 14 B y 15 en paralelo con una sesión coordinadora, créditos de AWS por actividades e imágenes comunes en GHCR, firmadas y para x86 y ARM | ✅ | [checkpoint](docs/fase-13-s-checkpoint.md) |
| 13 | Despliegue en AWS (nube principal de Genaipocs; cuenta personal en `eu-north-1`, capa base de 1 € y lo efímero con el crédito del plan Free, 31 € al mes): Terraform, ECS Fargate y EKS, Lambda, Bedrock, SQS, Aurora, API Gateway + WAF, CI/CD con OIDC. Parte sin coste fusionada (PR #40) | En curso | [plan](docs/plan-fases.md#fase-13--despliegue-en-aws-nube-principal-de-genaipocs) |
| 14 B | Despliegue espejo en Azure (cuenta personal, capa base de 1 € y lo efímero con 10 € como máximo): Container Apps y AKS efímero, Functions, Foundry, Service Bus, AI Search, APIM + Front Door, Terraform con backend remoto. Parte sin coste fusionada (PR #42) | En curso | [plan](docs/plan-fases.md#fase-14-b--despliegue-espejo-en-azure) |
| 15 | Despliegue espejo en GCP (cuenta personal, capa base de 1 € y lo efímero con 10 € como máximo): Cloud Run y GKE efímero, Agent Runtime, Pub/Sub, Cloud SQL / AlloyDB, Agent Retrieval, Cloud Armor. Parte sin coste (15.1–15.2) en la PR #41; 15.3, 15.4 y la parte local de la 15.5 en la PR #49; el resto, en una PR nueva | En curso | [plan](docs/plan-fases.md#fase-15--despliegue-espejo-en-gcp) |
| 16+ | Extras: MLOps, recomendador, multi-región, FinOps, vLLM, text-to-SQL analítico, mismo modelo por otra nube, GraphRAG | Plan | [plan](docs/plan-fases.md#fase-16--extras) |

✅* = implementación y pruebas locales cerradas; falta la validación en la nube ([pendientes](docs/pendientes-cloud.md)). En las fases 2–8, Azure se validó en el checkpoint 8→9 (3,76 €); faltan AWS y GCP (en GCP, todas las fases). Aviso: la suscripción de Azure de entonces se perdió el 20-11-2026; los resultados se conservan como histórico y los recursos se rehacen en otra suscripción ([pendientes](docs/pendientes-cloud.md)).

Preguntas y respuestas (técnicas y de negocio/stakeholders) de todas las fases, con respuestas
modelo y una chuleta Azure → AWS → GCP: [preguntas-y-respuestas.md](docs/preguntas-y-respuestas.md). Siglas,
términos y librerías del proyecto: [glosario.md](docs/glosario.md).

## Calidad y CI

`main` está protegida: los cambios llegan por PR (una por fase, fusionada con *merge commit* tras
revisión) y solo si pasa el check `release-gate`, que resume todos los jobs de la CI.

GitHub Actions ejecuta en cada PR y en cada merge a `main`: lint, formato, `mypy --strict`, tests, evals deterministas con
gate contra un baseline, tests de ataque en los 10 sabores, evals multi-agente en los 4 motores
(LangGraph, MAF, ADK y cola), build de las imágenes MCP y de especialistas A2A, dashboard y reglas
de alerta al día y probadas con `promtool`, configuración de los collectors de OpenTelemetry,
Terraform de las tres nubes (`validate` y `terraform test` con proveedores simulados), tests de
integración con PostgreSQL, RabbitMQ, Redis, Valkey, Azurite, y SQS y Pub/Sub emulados, y el job
`aws-emulator`: tests de SQS, S3, S3 Vectors y la Knowledge Base contra el AWS Emulator oficial y
el Terraform de AWS aplicado y destruido contra él (estado en memoria). Sin secretos y sin coste.

## Desarrollo con IA

El repo funciona igual con GitHub Copilot y con Claude Code, y todo el contexto vive en él (nada
depende de chats anteriores ni de la memoria privada de un agente):

| Qué | Dónde | Copilot | Claude Code |
|---|---|---|---|
| Reglas que aplican siempre | [AGENTS.md](AGENTS.md) | Lo carga solo | Por `CLAUDE.md` (`@AGENTS.md`) |
| Reglas por área | `.github/instructions/*.instructions.md` | Por `applyTo` | Por los punteros de `.claude/rules/` (generados con `scripts/sync_agent_rules.py`) |
| Procedimientos (skills) | `.claude/skills/*/SKILL.md` | Sí (lee `.claude/skills`) | Sí |
| Permisos y entorno | `.claude/settings.json` (versionado) y `.claude/settings.local.json` (personal) | — | Confirmación en commit, push, Terraform y borrados; `az`/`gcloud` aislados |
| Plan de todas las fases | [docs/plan-fases.md](docs/plan-fases.md) | | |
| Lo aprendido por el camino | [docs/lecciones-aprendidas.md](docs/lecciones-aprendidas.md) | | |

### Sesiones de trabajo

Una sesión por fase con todas sus subfases (un commit por subfase, una PR por fase), con un
mensaje corto; la skill reconstruye el contexto desde el repo (plan, rama, PR draft, docs y CI).
Sesión nueva con `retomar-fase` solo si el contexto pasa del ~70 % o se sigue otro día:

```text
Vamos a por la fase 13. Usa la skill iniciar-fase.                    # fase nueva (rama nueva desde main)
Seguimos con la fase 13. Usa la skill retomar-fase.                   # fase empezada, en sesión nueva
revisado                                                              # commit + push + PR de la subfase
dale                                                                  # empieza la subfase propuesta
```

Comprueba que la sesión arranca con el modelo Claude Opus más reciente y que, antes de implementar,
propone el plan de subfases (o la siguiente subfase) y espera tu visto bueno.

### Puesta en marcha de un clon

```powershell
git config core.hooksPath .githooks          # hook de términos prohibidos (una vez por clon)
# crea .secrets/forbidden_terms.txt (ignorado por Git): un término por línea (nombre real del
# cliente y sus variantes, marcas y medios, terceros); sin él el hook avisa y no bloquea
git config --local user.email <tu email personal de GitHub>   # la identidad global no se toca
```

Para Claude Code, crea `.claude/settings.local.json` (ignorado) con las rutas absolutas de los
perfiles aislados de las CLI:

```json
{ "env": { "AZURE_CONFIG_DIR": "C:\\Users\\<usuario>\\.azure-genaipocs",
           "CLOUDSDK_CONFIG": "C:\\Users\\<usuario>\\.gcloud-genaipocs", "PYTHONUTF8": "1" } }
```

## Contribuir y licencia

Issues y PR pequeñas son bienvenidas: puesta en marcha, comandos de verificación y reglas en
[CONTRIBUTING.md](CONTRIBUTING.md), con el [código de conducta](CODE_OF_CONDUCT.md). Las
vulnerabilidades se informan en privado ([SECURITY.md](SECURITY.md)).

Código y documentación con [licencia MIT](LICENSE).
