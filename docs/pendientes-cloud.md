# Pendientes con coste o nube

Todo lo que se aplazó al cerrar cada fase: la implementación local está hecha y probada, y falta
la validación en la nube. **Todo tiene coste o crea recursos: pedir confirmación antes de cada paso.**
Al completar uno, se marca `[x]` y se documenta el resultado en el doc de su fase.

Orden recomendado: primero la fase 2 (credenciales y modelos), que desbloquea el resto. En GCP,
antes la [fase 0](#fase-0) (proyecto, APIs y presupuesto).

**Quién los recorre (checkpoint P→13, 08-12-2026):** los de **Azure**, la [fase 14 A](plan-fases.md#fase-14-a--azure-con-créditos-recorrido-de-los-pendientes)
(va antes de la 13) en una suscripción con créditos gratuitos, donde los recursos pueden quedarse
para medir costes pasivos y activos; los de AWS y GCP, las fases 13 y 15, con un máximo de 10 € por fase y la
[política de limpieza](plan-fases.md#presupuesto-despliegues) (nada con coste encendido entre
sesiones). El presupuesto de 100 €/mes de la decisión de Azure de abajo es histórico.

**Fase 14 A cerrada (13-12-2026):** lo que validó en Azure lleva «**Azure hecho** en la 14 A.x» en
su casilla (la casilla sigue abierta si falta AWS o GCP); lo que queda de la propia fase, en
[su sección](#fase-14-a). Lo que necesita el sistema desplegado en HTTPS (APIM, OBO, A2A con Entra
ID, KEDA, Azure Load Testing) es de la 14 B.

**Decisión de Azure (checkpoint 8→9):** región `swedencentral`, tiers gratuitos donde no recorten
capacidades (Content Safety F0, plan gratuito del Semantic Ranker) y **AI Search Basic** (~70 €/mes
de coste fijo) para tener identidad gestionada, Semantic Ranker y Foundry IQ. Presupuesto del grupo
de recursos: 100 €/mes con alertas al 50, 75 y 100 %. AWS, más adelante.

**Decisión de GCP (checkpoint 12→13):** región `europe-west4`, presupuesto de 100 $ con alertas al
50, 75 y 100 % y `gcloud` aislado con `CLOUDSDK_CONFIG`. Desde el 16-11-2026 el crédito de prueba
ya no cubre Gemini ni Agent Platform: se paga con la cuenta de facturación activada
([preparar las cuentas](preparar-cuentas-cloud.md), checkpoint G→13 B). Los
pendientes de GCP están en la sección de cada fase ([plan](fase-13-12-checkpoint.md#plan-gcp));
Vector Search y RAG Engine serán efímeros, como AI Search.

**Emuladores (checkpoint G→13, 22-11-2026).** Antes de cualquier `apply` en AWS, el módulo
`infra/terraform/aws` ya se aplica entero contra el AWS Emulator en cada PR (job `aws-emulator`),
salvo el autoescalado de ECS (`PutScalingPolicy` con *metric math*: 501) y los targets del MCP
gateway; y SQS, S3, S3 Vectors y la ingesta de la KB tienen tests de integración contra él. Azure:
la subida de blobs del carril A, contra Azurite. **Ninguna casilla se cierra por eso**: lo que se
valida en la nube (modelos, IAM y Entra ID reales, AI Search, Vector Search, RAG Engine, Cloud
Storage, cuotas) no lo cubre ningún emulador ([qué cubre cada uno](fase-13-g-checkpoint.md)).

**Validación de GCP (pasada cerrada en la 12.G6, 22-11-2026).** Quedan 63 casillas abiertas: 5 de
la fase 0, 7 de la 2, 4 de la 3, 4 de la 4, 4 de la 5, 4 de la 6, 5 de la 7, 5 de la 8, 6 de la 9,
8 de la 10, 3 de la 11 y 8 de la 12. No es una tarea por casilla: se agrupan por lo que
encienden, para pagar cada recurso con coste por hora una sola vez.

| Sesión | Qué | Por qué en ese orden |
|---|---|---|
| 1 | [Fase 0](#fase-0) y [2.G](#fase-2-gcp): proyecto, APIs, presupuesto, ADC y Gemini | Coste 0 y céntimos. Desbloquea todo lo demás y da las **respuestas reales** con las que sustituir los dobles |
| 2 | [3.G](#fase-3-gcp), [4.G](#fase-4-gcp) y [5.G](#fase-5-gcp): Pub/Sub, Agent Retrieval, RAG Engine y Agent Search, y sus evals | Los recursos efímeros de RAG se encienden una vez, se indexa, se evalúa y se apagan |
| 3 | [6.G](#fase-6-gcp), [7.G](#fase-7-gcp) y [8.G](#fase-8-gcp): MCP en Cloud Run, Agent Runtime, Model Armor y SDP | Agentes y guardrails sobre los modelos ya validados. Apigee y Agent Gateway, solo si el presupuesto lo permite |
| 4 | [9.G](#fase-9-gcp), [10.G](#fase-10-gcp) y [11.G](#fase-11-gcp): A2A, Workflows, Memorystore, CREMA, Cloud Armor y el collector | Lo que tiene coste por hora o por mes (Memorystore, worker pools, ALB): todo junto y apagado al terminar |
| 5 | [12.G](#fase-12-gcp): juez Gemini, Evaluation Service, red teaming, prompts y experimentos | Céntimos, pero necesita las etiquetas humanas de la calibración |

<a id="validacion-pasada-p"></a>

**Validación de la pasada P (completa en la 4.P, 07-12-2026; repaso en el checkpoint P→13).**
Quedan 45 casillas abiertas: 3 de la [2.P](#fase-2-paridad), 4 de la [3.P](#fase-3-paridad), 5
de la [4.P](#fase-4-paridad), 5 de la [5.P](#fase-5-paridad), 8 de la [6.P](#fase-6-paridad), 4
de la [7.P](#fase-7-paridad), 6 de la [8.P](#fase-8-paridad), 3 de la [9.P](#fase-9-paridad) y 7
de la [12.P](#fase-12-paridad). Se reparten según necesiten o no el sistema desplegado:

| Cuándo | Qué | Por qué |
|---|---|---|
| En cualquier sesión de la nube, desde el portátil (antes o al empezar su fase de despliegue) | Router gestionado (2.P); parsing, eventos y Event Hubs (3.P); bases de datos efímeras abiertas a una IP (4.P); Bedrock Evaluations (5.P); registros MCP (6.P1); memoria de Foundry y AgentCore harness (7.P); PII de Azure y AWS desde local (8.P); espera humana y consola de operaciones (9.P); prompts y MLflow gestionados (12.P1–12.P4) | Coste 0 o céntimos, y dan las **respuestas reales** para los dobles antes de desplegar encima |
| Con el despliegue de su nube (fases 13–15) | MSK Serverless y Managed Kafka desde la VPC (3.P); AgentCore Policy y OAuth saliente (6.P2–6.P3); permiso de Comprehend en el runtime (8.P3); evaluación online gestionada y canal de evaluación (12.P5–12.P6) | Necesitan red privada, servidores en HTTPS o el agente desplegado; están en el apartado "Heredado" de cada fase del [plan](plan-fases.md) |

**Renombrado a Genaipocs (15-11-2026):** el código y Terraform usan ahora `genaipocs`. Los
recursos de Azure que se crearon con el nombre antiguo **ya no existen** (Sergio los borró), pero
el estado local (`terraform.tfstate`, que no se edita a mano) todavía los lista: el próximo `plan`
los verá como desaparecidos y propondrá **crearlos** con los nombres nuevos (`rg-genaipocs-dev`,
`aif-genaipocs-dev-swc-001`, `stgenaipocsdevswc001`...). Antes de aplicarlo, con confirmación:
comprobar que los nombres nuevos están libres (`az storage account check-name`,
`az servicebus namespace exists`, `checkNameAvailability` de AI Services), purgar de la papelera
lo borrado que retenga nombre (AI Services, Content Safety), revisar el `plan` entero y volcar
las salidas nuevas al `.env`. El perfil aislado de la CLI es ahora
`%USERPROFILE%\.azure-genaipocs` (movido, con la sesión intacta). AWS y GCP no se han aplicado.

**Suscripción de Azure perdida (20-11-2026):** Sergio eliminó el grupo de recursos y todos sus
recursos, y ya no hay acceso a esa suscripción. Todo lo de Azure (fases 2–8 y el checkpoint
8→9) se rehará en **otra suscripción**: los resultados medidos en los docs se conservan como
histórico, pero ningún recurso, endpoint ni identificador de entonces sirve. El `.env` local ya no
tiene endpoints ni IDs de Azure (vuelven a los valores de `.env.example`). Antes del primer `plan`
en la suscripción nueva: `az login` en el perfil aislado con la cuenta nueva (aún guarda la sesión
de la antigua), `subscription_id` nuevo en `infra/terraform/azure/terraform.tfvars` (ahora tiene el
marcador de la plantilla), comprobar cuotas de modelos y nombres libres en la suscripción y región
nuevas, y volcar las salidas al `.env`. El estado de Terraform de la suscripción perdida se archivó
fuera del repo (`%USERPROFILE%\.genaipocs-archive\azure-2026-11-20\`), así que el próximo `plan`
empieza limpio y propone crearlo todo.

**Suscripción con créditos de la 14 A (08-12-2026, 14 A.1):** perfil `%USERPROFILE%\.azure-genaipocs-14a`,
workspace de Terraform `creditos` y `-var-file=creditos.tfvars` en cada `plan`/`apply`
([fase 14 A](fase-14-a-azure-creditos.md)). Capa base aplicada (grupo de recursos, presupuesto por
periodo de facturación, Service Bus Basic, Storage y roles). Los `gpt-4.1` no tienen cuota en esa
suscripción: desde la 14 A.2 (08-12-2026) los modelos son `gpt-5.6-terra` (potente), `gpt-5.6-luna`
(barato) y `gpt-5.6-sol` (juez), con la API v1 y `reasoning_effort=none`; donde una casilla dice
`gpt-4.1`, léase su equivalente. Los comandos de
abajo con `terraform apply` llevan allí `-var-file=creditos.tfvars`.

**AI Search es efímero** (`search_enabled`): se cobra por hora aunque no se use, así que solo existe
durante las sesiones de trabajo (p. ej., de viernes a domingo). El nombre y el endpoint no cambian.

```powershell
$env:AZURE_CONFIG_DIR = "$env:USERPROFILE\.azure-genaipocs"; az account show -o table
# Al empezar: search_enabled = true en terraform.tfvars y después
terraform -chdir=infra/terraform/azure apply
uv run python scripts/provision_search_index.py --apply   # índice del carril B
uv run python scripts/classify_corpus.py                  # corpus de evals con ACL explícita
# Carril B (worker en otra terminal con INDEXER__BROKER=servicebus, INDEXER__EMBEDDINGS=azure,
# INDEXER__VECTOR_STORE=azure_search; PostgreSQL arrancado para el ledger):
uv run python -m indexer.producer --source data/synthetic/knowledge-classified.jsonl
# Si se usan: carril A y Foundry IQ
uv run python scripts/managed_ingestion.py azure --source data/synthetic/knowledge-classified.jsonl --apply
uv run python scripts/provision_foundry_iq.py --apply
# Al terminar: search_enabled = false y
terraform -chdir=infra/terraform/azure apply
```

<a id="fase-0"></a>

## Fase 0 · Cimientos: GCP ([doc](fase-0-cimientos.md#7-gcp-pasada-0g))

Desbloquea todos los pendientes de GCP de las fases siguientes. Coste 0: APIs, presupuesto,
cuentas de servicio y federación no se facturan.

```powershell
$env:CLOUDSDK_CONFIG = "$env:USERPROFILE\.gcloud-genaipocs"; gcloud config list
gcloud auth login ; gcloud auth application-default login     # ADC de usuario, sin claves JSON
terraform -chdir=infra/terraform/gcp init
terraform -chdir=infra/terraform/gcp plan     # revisar antes del apply
```

- [x] **Cuenta y proyecto** ([preparar las cuentas](preparar-cuentas-cloud.md)): cuenta de facturación de pago (el crédito de prueba ya no cubre Gemini ni Agent Platform), proyecto `genaipocs-dev-<sufijo>` vinculado a la cuenta de facturación y `gcloud` aislado con `CLOUDSDK_CONFIG`. Anotar la moneda de la cuenta (el presupuesto la hereda). **Hecho en la [15.1](fase-15-gcp.md#151--capa-base-y-presupuesto) (19-12-2026):** cuenta de 2018 reabierta en EUR, proyecto creado con `gcloud` y bucket del estado en `europe-west4`.
- [x] **`terraform apply`** de `infra/terraform/gcp` con `terraform.tfvars` (copia de la plantilla): 15 APIs, presupuesto de 100 con alertas al 50/75/100 % sobre el gasto **bruto**, cuenta de servicio `genaipocs-dev-app` con *impersonation* para el usuario y federación de GitHub Actions. **Hecho en la [15.1](fase-15-gcp.md#151--capa-base-y-presupuesto) (19-12-2026)** con el alcance del checkpoint S→13: 128 recursos de coste 0 (33 APIs), presupuesto mensual de 1 € (50/90/100 %) y de la fase de 11 € con avisos por Pub/Sub, y estado en Cloud Storage.
  - [ ] Comprobar que llega el correo del canal de notificación (botón de prueba del canal en la consola de Monitoring o la primera alerta del presupuesto).
- [x] **Suplantación desde local**: `GCP__IMPERSONATE_SERVICE_ACCOUNT` en el `.env` y `gcloud auth print-access-token --impersonate-service-account=<cuenta>` responde. **Hecho en la [15.1](fase-15-gcp.md#151--capa-base-y-presupuesto) (19-12-2026):** el token responde; `GCP__PROJECT` y `GCP__IMPERSONATE_SERVICE_ACCOUNT` (output `app_service_account`) van al `.env` local.
- [ ] **Federación de la CI** (fase 15): workflow en `main` con `google-github-actions/auth` (`workload_identity_provider` y `service_account` de los outputs) y comprobar que un workflow de una PR **no** obtiene credenciales.
- [x] **Pub/Sub real frente al emulador** (con la 3.G1): el smoke test contra un tema real y anotar diferencias (p. ej., *dead-letter topic*, que el emulador puede no soportar). **Hecho el 01-01-2027 ([15.4](fase-15-gcp.md#pubsub-real-medido-el-01-01-2027)):** mismo comportamiento, también la DLQ; cambian los tiempos.

## Fase 2 · Capa de modelos ([doc](fase-2-modelos.md))

- [x] **Azure CLI** autenticada en un perfil aislado (`AZURE_CONFIG_DIR=%USERPROFILE%\.azure-genaipocs`), suscripción personal de desarrollo, ya eliminada (17-10-2026).
- [ ] **AWS CLI**: instalada y con sesión (`aws login --region eu-north-1 --profile genaipocs`, checkpoint G→13 B.4); falta `BEDROCK__PROFILE=genaipocs` en el `.env` y la región que se decida al iniciar la [fase 13](plan-fases.md#fase-13--despliegue-en-aws-producción-principal) ([cuentas](preparar-cuentas-cloud.md#11-aws-dos-tipos-de-cuenta)).
- [x] **Azure AI Foundry** como código (`foundry.tf`): cuenta AI Services, proyecto `genaipocs` y despliegues `gpt-4.1-mini`, `gpt-4.1-nano` y `text-embedding-3-small` en `swedencentral`, **DataZoneStandard** (chat 200 K TPM desde el 18-10-2026; embeddings 50 K), con *Cognitive Services OpenAI User* y *Foundry User* para el usuario. `terraform apply` del grupo `rg-genaipocs-dev` (17 recursos; AI Search apagado) el 17-10-2026. Prueba de humo: `gpt-4.1-nano` responde con Entra ID (16 + 2 tokens, 0,0000024 $) y el embedding devuelve 1024 dimensiones. Hallazgos: el proyecto debe crearse en serie con los despliegues (409) y el rol "Azure AI User" se llama ahora "Foundry User". El 18-10-2026 los recursos se recrearon con nombres CAF (`aif-genaipocs-dev-swc-001`...), sin sufijo aleatorio.
- [ ] **Bedrock** (`eu-west-1`): formulario de primer uso de Anthropic para Claude Haiku 4.5; Nova Lite y el resto se habilitan solos en la primera invocación, que acepta su EULA ([preparar las cuentas](preparar-cuentas-cloud.md)).
- [x] Azure (18-10-2026): `llm_cache_benchmark.py` en los dos tiers (caché −58 % de coste, 98 % de tokens cacheados desde la 2.ª llamada) y `llm_gateway_demo.py` con `native`, `litellm` y router LLM (20/20; el router LLM duplica llamadas sin mejorar el enrutado). Trazas en Langfuse. Capacidad subida a 200 K TPM tras un 429 con 50 K. Detalle en [fase 2](fase-2-modelos.md).
- [ ] AWS: repetir ambos scripts con `--provider aws` y probar el fallback entre proveedores.
- [ ] Langfuse local sigue en la imagen `langfuse:3` (OSS v3, parches de seguridad hasta 31-01-2027). El SDK Python v4 es compatible (servidor ≥ 3.63.0). Valorar migrar a la imagen v4 en la fase 11. Ojo: las APIs de lectura nuevas del SDK v4 (`api.observations`, `api.metrics`) necesitan servidor v4; contra el v3 se usa `api.legacy.observations_v1`.

<a id="fase-2-gcp"></a>

### GCP (pasada 2.G)

Requiere la [fase 0 de GCP](#fase-0) (proyecto, `apply` y suplantación). Gemini se paga por token:
la prueba de humo cuesta céntimos.

```powershell
$env:CLOUDSDK_CONFIG = "$env:USERPROFILE\.gcloud-genaipocs"; gcloud config list
terraform -chdir=infra/terraform/gcp plan     # solo debe añadir roles/aiplatform.user
```

- [ ] **`apply` del rol** `roles/aiplatform.user` para `genaipocs-dev-app` (2.G1) y comprobar la suplantación con una llamada real (un 403 justo después suele ser propagación).
- [ ] **Prueba de humo** con `LLM_PROVIDER=gcp`: `gemini-4-hydrogen` y `gemini-3.5-flash-lite` responden en `global`; anotar el `model_version` real, los tokens de razonamiento con `thinking_level=low` y si `eu` sirve los dos modelos.
- [ ] **Tools con firma**: un bucle de dos pasos con llamadas en paralelo (`scripts/tool_loop_demo.py`) y otro con historial de Azure (fallback a mitad de conversación) para ver el valor ficticio aceptado. Capturar las respuestas reales y sustituir los dobles de `test_gemini_adapter.py`.
- [ ] **Precios en Agent Platform**: confirmar los de `pricing.py` (se tomaron de la Developer API) y el recargo de `eu`.
- [ ] **Gateway con tres nubes** (2.G2): `llm_gateway_demo.py --limit 20` con `LLM_PROVIDER=gcp` en los dos motores (`native` y `litellm`) y comparar acierto, enrutado y coste con los de Azure; después, la cadena `LLM_GATEWAY__FALLBACK_PROVIDERS=aws,gcp` forzando un fallo del principal (p. ej., un despliegue inexistente) y ver en Langfuse el salto.
- [ ] **Caché implícita frente a explícita** (2.G3): `llm_cache_benchmark.py --provider gcp --tier cheap` con `--gemini-cache implicit` y `explicit` (5 llamadas por modo), y `--tier strong` para ver que Hydrogen degrada a la implícita. Anotar el acierto real de la implícita, el coste de escritura y almacenamiento de la explícita y confirmar en `gcloud`/consola que la caché se borra al terminar. Comprobar el mínimo de tokens real de Flash-Lite y si `global` admite cachés explícitas.
- [ ] **LiteLLM con firmas reales**: un bucle de tools con `LLM_GATEWAY__ENGINE=litellm` y Gemini, para confirmar que la firma separada del id (`provider_specific_fields`) es la que LiteLLM devuelve a Gemini, y el aviso de temperatura en el log.

<a id="fase-2-paridad"></a>

### Paridad (pasada 2.P)

Coste: céntimos por demo (tarifa del router + modelos). Lo de AWS espera a la región de la
[fase 13](plan-fases.md#fase-13--despliegue-en-aws-nube-principal-de-genaipocs): el router de Bedrock no
está en `eu-north-1`.

- [x] **Azure** (08-12-2026, [14 A.2](fase-14-a-azure-creditos.md#14-a2-medido-el-08-12-2026), con
  `gpt-5.6-luna` + `gpt-5.6-terra`): 20/20 en los dos modos; el gestionado manda 5 al potente (el
  heurístico, 2) y cuesta 0,0106 € frente a 0,0054 €; `model` devuelve el modelo elegido y la API v1
  sirve el despliegue. Lo que se pedía: `model_router_enabled = true` y `terraform -chdir=infra/terraform/azure plan`/`apply`
  (solo debe añadir `azapi_resource.model_router`); después
  `llm_gateway_demo.py --limit 20 --router heuristic managed` con `LLM_PROVIDER=azure`. Anotar
  acierto, reparto de modelos (¿elige `gpt-4.1-nano` donde la heurística lo hacía?), coste con la
  tarifa del router y latencia (el router añade un salto). Confirmar que `api_version` 2024-10-21
  sirve el despliegue `model-router` y que `model` devuelve el modelo elegido.
- [ ] **AWS**: `aws bedrock list-prompt-routers` en la región elegida, copiar el ARN del router por
  defecto de Nova a `BEDROCK__PROMPT_ROUTER_ARN` y repetir la demo con `LLM_PROVIDER=aws`.
  Confirmar `trace.promptRouter.invokedModelId` en `converse` y en `converse_stream`, si el router
  admite el *tool use* forzado de los *structured outputs* y cómo enruta los emails en español.
- [ ] **GCP**: la demo con `LLM_PROVIDER=gcp`. Confirmar si `model-optimizer-exp-04-09` sigue
  respondiendo con `model_selection_config` (si no, probar `routing_config.auto_mode`), qué modelos
  elige (`model_version`) y si cobra algo aparte del modelo.
- [ ] Rellenar la tabla "Comportamiento por proveedor" de
  [fase 2 · 11.3](fase-2-modelos.md#113-comparativa-routing-propio-frente-a-router-gestionado).

## Fase 3 · Indexación ([doc](fase-3-comparativa.md))

- [x] Azure (18-10-2026): Terraform aplicado (AI Search Basic en `francecentral`), outputs en el `.env`, corpus clasificado con ACL (`scripts/classify_corpus.py`), carril B con Service Bus + Foundry + AI Search y carril A con indexer + skillset (vectorizador verificado). Medidas y hallazgos en [fase 3](fase-3-comparativa.md#6-resultados-en-azure-18-10-2026).
- [x] Indexer del carril A que reprocesaba todos los blobs (18-10-2026): era `managed_ingestion.py`, que los resubía siempre. Ahora solo sube si cambia el MD5 o los metadatos; sin cambios = 0 procesados.
- [ ] AWS: `terraform apply` en `infra/terraform/aws`, carril B con `INDEXER__EMBEDDINGS=bedrock`, `INDEXER__VECTOR_STORE=s3_vectors` e `INDEXER__BROKER=sqs`, y carril A con `scripts/managed_ingestion.py aws --apply`.
- [x] Coste real con Cost Management (20-10-2026): indexar por cualquiera de los dos carriles cuesta céntimos (embeddings 0,005 €, Service Bus ~0); lo que pesa es AI Search por horas (0,44 € en ≈ 3,7 h). Detalle en el [checkpoint](fase-9-8-checkpoint.md#6-coste-real-cost-management-1720-de-octubre). AWS (Cost Explorer), pendiente.

<a id="fase-3-gcp"></a>

### GCP (pasada 3.G)

Requiere la [fase 0 de GCP](#fase-0) (proyecto, `apply` y suplantación). Pub/Sub se paga por
volumen (los primeros 10 GiB al mes son gratis): su prueba cuesta 0. Los embeddings del corpus
cuestan céntimos. Agent Retrieval se paga por uso (almacenamiento por GiB-hora, lecturas y
escrituras) y es **efímero** (`vector_search_enabled`): hacer todo el carril B en una sola sesión.
RAG Engine (carril A) en nivel Basic se paga **por horas** (Spanner): también efímero
(`rag_engine_enabled`), en la misma sesión.

```powershell
$env:CLOUDSDK_CONFIG = "$env:USERPROFILE\.gcloud-genaipocs"; gcloud config list
terraform -chdir=infra/terraform/gcp plan     # pubsub.tf: 2 temas, 2 suscripciones y 6 permisos
# Carril B: vector_search_enabled = true en terraform.tfvars; al terminar, false y otro apply
```

- [ ] **Pub/Sub real** (3.G1): `apply` de `pubsub.tf` y el indexer con `INDEXER__BROKER=pubsub` (sin `PUBSUB__EMULATOR_HOST`), primero con `--limit 20` y después `--poison`. Comprobar que el envenenado llega a `knowledge.documents.dlq`, que un fallo transitorio forzado agota las 5 entregas con el backoff de 10 a 300 s y que `delivery_attempt` cuenta igual que en el emulador (en la nube es aproximado). Si la DLQ no recibe nada, revisar los permisos del agente de servicio (la consola lo avisa en la suscripción). **Hecho con el adaptador el 01-01-2027 ([15.4](fase-15-gcp.md#pubsub-real-medido-el-01-01-2027)):** DLQ, 5 entregas con backoff y `delivery_attempt` igual que en el emulador. Falta el indexer completo (`--limit 20` y `--poison`).
- [ ] **Embeddings de Gemini** (3.G2): con `INDEXER__EMBEDDINGS=gcp`, confirmar cuántos textos admite `gemini-embedding-001` por petición en Agent Platform (la REST dice 1; si es así, `GEMINI__EMBEDDING_BATCH_SIZE=1`), que los vectores llegan a 1024 y si vienen ya normalizados, y el precio por token. Capturar una respuesta real para los dobles de `test_gemini_embeddings.py`.
- [ ] **Agent Retrieval** (3.G2): `vector_search_enabled = true`, `apply` (añade la API `vectorsearch.googleapis.com`, la colección y `roles/vectorsearch.dataObjectWriter`), `uv run python -m indexer.forget_ledger gcp_vector_search` y el carril B completo (`INDEXER__BROKER=pubsub`, `INDEXER__EMBEDDINGS=gcp`, `INDEXER__VECTOR_STORE=gcp_vector_search`) con el corpus clasificado. Medir como en Azure (ingesta, republicar = 0 embeddings, 1 cambio = 1, latencia p50/p95 con `indexer.search`). Comprobar: si `batch_create` es atómico ante un `AlreadyExists`, que la distancia `COSINE_DISTANCE` es `1 - coseno`, que los filtros funcionan sin índice y si hay algún coste fijo sin índice ANN (facturación por SKU al día siguiente). Capturar respuestas reales para `test_gcp_vector_search.py`. Al terminar, `vector_search_enabled = false`.
- [ ] **RAG Engine** (3.G3): `rag_engine_enabled = true` y `apply` (Spanner de 100 PU **por horas**: hacerlo en la misma sesión que el carril B), salidas `rag_docs_bucket` y `rag_corpora` al `.env` (`GCP_RAG_ENGINE__*`) y `managed_ingestion.py gcp --source data/synthetic/knowledge-classified.jsonl --apply`. Medir como en Azure: 116 documentos → chunks por corpus (114 públicos y 2 internos), republicar sin cambios = 0 subidos y todos omitidos, 1 cambio = 1 subido y ¿1 reimportado? (comprobar si `import_files` reimporta un objeto **modificado** con la misma ruta; si no, borrar su `RagFile` antes). Comprobar también: que RAG Engine admite `gemini-embedding-001` en `europe-west4` (si no, `rag_embedding_model = "text-multilingual-embedding-002"`), qué URI devuelve cada `RagFile` al importar un prefijo (lo usa `prune`), mover un documento de `public` a `internal` y ver que sale del corpus público, y el orden al apagar (corpus borrados y `Unprovisioned`). Al terminar, `rag_engine_enabled = false` y `apply`; confirmar en la facturación que Spanner deja de cobrar.

<a id="fase-3-paridad"></a>

### Paridad (pasada 3.P)

Coste: céntimos (3 documentos pequeños; ~10 $ por 1.000 páginas en Azure y GCP, 0,010 $ por
página en AWS). Los recursos los crea el Terraform de la 3.P3. Hacerlo con
`DOCUMENTS__PARSER=<nube>` y el worker leyendo de `data/documents/` (claim-check local).

- [ ] **Recursos del parsing** (3.P3; **Azure hecho** el 08-12-2026 en la [14 A.3](fase-14-a-azure-creditos.md#14-a3-medido-el-08-12-2026): F0 con Entra ID), todos con `document_parsing_enabled = true`, `plan`
  revisado y `apply`:
  - Azure: cuenta `di-genaipocs-dev-swc-001` (`FormRecognizer` F0, sin claves) y rol
    `Cognitive Services User` para quien despliega. Antes, `checkDomainAvailability` del
    subdominio y comprobar que la suscripción no tiene ya un F0 de Document Intelligence (uno por
    suscripción; si lo hay, `document_intelligence_sku = "S0"`). Output
    `document_intelligence_endpoint` → `DOCUMENTS__AZURE_ENDPOINT`. F0 solo analiza las dos
    primeras páginas: el PDF de ejemplo tiene dos.
  - AWS: proyecto `genaipocs-dev-documents` (BDA `SYNC`, Markdown, sin campos generativos) y
    política `genaipocs-dev-document-parsing`, adjuntada a la identidad de `DOCUMENTS__AWS_PROFILE`.
    Output `document_parsing` → `DOCUMENTS__BDA_PROJECT_ARN` y `__BDA_PROFILE_ARN`. Comprobar: que
    la acción IAM es `bedrock:InvokeDataAutomation` (si da `AccessDenied`, mirar CloudTrail), que el
    proyecto queda en la etapa `LIVE` (la que usa el adaptador) y si el perfil de la UE necesita
    permiso en las seis regiones a las que enruta o basta con la propia.
  - GCP: procesador Layout Parser en `eu` y `roles/documentai.apiUser` para `genaipocs-dev-app`
    (la API `documentai.googleapis.com` entra en `var.services`). Output `document_ai_processor`
    → `DOCUMENTS__GCP_PROCESSOR`. Comprobar qué versión queda por defecto en `eu`.
  - Al terminar, `document_parsing_enabled = false` y `apply` (no tienen coste fijo, pero así no
    queda nada sin usar).

- [ ] **Parsing real** (3.P2; **Azure hecho** el 08-12-2026 en la [14 A.3](fase-14-a-azure-creditos.md#14-a3-medido-el-08-12-2026): PDF y HTML con las
  tablas del test de paridad, republicar sale de la caché; el Markdown daba `400 InvalidContent` y
  ahora va al parser local): `indexer.producer --documents data/documents` con cada parser y
  la caché activa. Capturar la respuesta real de los tres (Markdown de Document Intelligence,
  `standardOutput` de BDA, `document_layout` de Document AI) y sustituir los dobles de
  `test_document_parsers_cloud.py` si la forma difiere. Comprobar: que la tabla de zonas sale igual
  en las tres (el test de paridad), cuántas páginas y tablas cuenta cada una, que republicar el PDF
  da un acierto de la caché (`parsed_documents`) sin llamar al servicio, y el coste por página en
  la facturación. AWS: si `invoke_data_automation` (síncrona) admite PDF de 2 páginas en la región
  y con el perfil `eu.data-automation-v1`; si no, pasar a `invoke_data_automation_async` por S3.
  GCP: qué región documenta la v3.5 del Layout Parser y si mejora las tablas frente a la v1.0.

- [ ] **Eventos "documento publicado"** (3.P4, con el Terraform de la 3.P5; **Azure hecho** el
  08-12-2026 en la [14 A.3](fase-14-a-azure-creditos.md#14-a3-medido-el-08-12-2026): ~1 s por operación, un CloudEvent por mensaje): subir y borrar
  `data/documents/` en el bucket de cada nube con el worker escuchando (`INDEXER__BROKER=servicebus|
  sqs|pubsub`) y comprobar que el índice sigue al bucket sin publicar comandos. Capturar un aviso
  real de cada nube y sustituir los de `services/indexer/tests/storage_events/` si la forma difiere.
  Comprobar: Azure, que Event Grid entrega a Service Bus un CloudEvent por mensaje (cuerpo JSON, no
  una lista) y si una subida grande por bloques da un solo `BlobCreated` (`PutBlockList`); AWS, si
  EventBridge manda la clave **sin codificar** (el emulador sí; S3 → SQS directo la codifica con
  `+`) y si sobrescribir da un solo `Object Created`; GCP, que la notificación lleva el recurso del
  objeto en `JSON_API_V1` también al borrar y el par FINALIZE + DELETE al sobrescribir. Medir la
  latencia subida → indexado en las tres.
  Recursos (3.P5), con `document_events_enabled = true`, `plan` revisado y `apply`:
  - Azure: contenedor `documents` en la cuenta del carril A, system topic `evgt-genaipocs-dev-swc-001`
    (identidad del sistema) con rol `Azure Service Bus Data Sender` sobre `knowledge.documents` y
    suscripción `document-published` (CloudEvents, filtro por el contenedor). Output
    `document_events` → `DOCUMENTS__BLOB_ACCOUNT_URL` y `__BLOB_CONTAINER`. Si el primer aviso no
    llega, mirar las métricas de entrega del system topic (un 401 es el rol propagándose).
  - AWS: bucket `genaipocs-dev-documents-<cuenta>` con notificaciones a EventBridge, regla
    `genaipocs-dev-document-published` → `knowledge-documents` y política de la cola limitada a la
    regla (`aws:SourceArn`); la política del worker gana `s3:GetObject` sobre el bucket. Output
    `document_events` → `DOCUMENTS__S3_BUCKET`. Ya aplicado contra el AWS Emulator en la CI.
  - GCP: bucket `<proyecto>-documents` con notificación `JSON_API_V1` (FINALIZE, DELETE y
    METADATA_UPDATE) a `knowledge.documents`, `roles/pubsub.publisher` para el agente de servicio
    de Cloud Storage y `roles/storage.objectViewer` para `genaipocs-dev-app`. Output
    `document_events` → `DOCUMENTS__GCS_BUCKET`.
  - Al terminar, vaciar los buckets (en GCP es obligatorio: `force_destroy = false`), poner
    `document_events_enabled = false` y `apply`.

- [ ] **Log tipo Kafka** (3.P6, con el Terraform de la 3.P7; **Azure hecho** el 08-12-2026 en la
  [14 A.3](fase-14-a-azure-creditos.md#14-a3-medido-el-08-12-2026): 116 documentos en 69 s, relectura de 116 mensajes; Event Hubs sigue encendido hasta la
  14 A.9): el mismo worker con
  `INDEXER__BROKER=kafka` contra Event Hubs Standard (9093, SASL_SSL), MSK Serverless y GCP
  Managed Kafka, con autenticación sin claves (3.P7). Repetir el contrato de brokers y la relectura
  (`indexer.replay`), y comprobar: cuántas particiones y qué retención da cada uno, que el commit
  después del handler y la DLQ se comportan igual que en el emulador, y la latencia publicar →
  indexado. Event Hubs: si el grupo de consumidores Kafka se crea solo (en el emulador sí).
  Recursos (3.P7), con `event_log_enabled = true`, `plan` revisado, `apply` y, al terminar,
  `event_log_enabled = false` y `apply` en la misma sesión:
  - Azure (el más barato y el único público: se prueba desde el portátil): namespace
    `evhns-genaipocs-dev-swc-001` Standard sin SAS, temas `knowledge.documents` (2) y `.dlq` (1),
    roles Data Sender y Data Receiver. `.env`: `KAFKA__BOOTSTRAP_SERVERS` = output `event_log`,
    `KAFKA__SECURITY_PROTOCOL=SASL_SSL`, `KAFKA__SASL_MECHANISM=OAUTHBEARER`,
    `KAFKA__OAUTH_PROVIDER=azure`. Antes, comprobar el nombre (`az eventhubs namespace exists`).
  - AWS (~0,75 $/h: una o dos horas como mucho, con el presupuesto de 100 $): MSK Serverless con
    IAM en la VPC por defecto. **Privado**: se prueba desde dentro de la VPC (tarea de ECS de la
    fase 13 o CloudShell en la VPC). Crear los temas con `scripts/provision_kafka_topics.py --apply`
    (MSK Serverless no tiene API de temas) con la política `event_log_admin`; el worker, con
    `event_log_client`. Comprobar que `aws_msk_serverless_cluster` coge 3 subredes de la VPC por
    defecto en zonas distintas y que el token del firmador basta (`KAFKA__OAUTH_PROVIDER=aws`).
  - GCP (~0,3 $/h con el mínimo de 3 vCPU; mirar el precio real): Managed Kafka **privado** en la
    subred `default` de `europe-west4` (comprobar que existe; si no, `event_log_subnet`). Se prueba
    desde la VPC (Cloud Run con salida a la VPC, fase 15, o una VM). Comprobar el formato del token
    (`KAFKA__OAUTH_PROVIDER=gcp`, con ADC de usuario `KAFKA__GCP_PRINCIPAL`), el puerto del
    `bootstrap_address` y si `public_cluster_config` (IPs permitidas) permitiría probar desde fuera.

## Fase 4 · Retrieval ([doc](fase-4-retrieval.md))

Requiere antes los pendientes de las fases 2 y 3.

- [x] Azure (18-10-2026): corpus clasificado con ACL explícita e ingerido en el índice `knowledge`; AI Search Basic con Semantic Ranker; Foundry IQ aprovisionado (KB en preview con esfuerzo `minimal`, salida extractiva y 5 documentos) y comparativa A/B/C con el golden dataset completo. Resultados y hallazgos en [fase 4](fase-4-retrieval.md#resultados-en-azure-18-10-2026).
- [ ] AWS: resincronizar Bedrock KB con los sidecars con ACL, habilitar Cohere Rerank (`BEDROCK__RERANK_MODEL_ARN`, `BEDROCK_KB__GENERATION_MODEL_ARN`) y repetir la comparativa con `RETRIEVAL__RERANKER=bedrock` y `RETRIEVAL__MANAGED=bedrock_kb`.
- [x] Estrategias con LLM (rewrite, HyDE, subpreguntas, router, auto) sobre AI Search con el golden dataset (18-10-2026, 0,10 $): ninguna mejora a la híbrida + Semantic Ranker y todas triplican la latencia. Informe en `evals/reports/azure/retrieval-llm.md`.

<a id="fase-4-gcp"></a>

### GCP (pasada 4.G)

Requiere los [pendientes de GCP de la fase 3](#fase-3-gcp) con el corpus clasificado ya ingerido:
hacerlo **en la misma sesión** que el carril B de la 3.G2 (`vector_search_enabled` efímero). La
consulta cuesta céntimos: embeddings de Gemini por pregunta, lecturas de Agent Retrieval y la
Ranking API (~1 $ por 1000 consultas según fuentes de terceros; confirmar el precio oficial).

- [ ] **Carril B con Agent Retrieval** (4.G1): `apply` (añade `roles/discoveryengine.viewer` a la cuenta de la app), `uv run python -m rag_evals.retrieval_eval --engine gcp --engine gcp-semantic` → `evals/reports/gcp/`. Comparar con [Azure](fase-4-retrieval.md#resultados-en-azure-18-10-2026): hit@1, nDCG@5, recall@5, 0 fugas y latencia p50/p95 de BM25, vector, híbrida, híbrida + Ranking API (`rerank`) e híbrida + VertexRanker. Comprobar: qué devuelve `distance` en el batch (RRF y VertexRanker: escala y orden descendente), si `TextSearch` funciona sin índice y con texto en español (sin *stemming*), que el filtro `$in` de ACL más `$and` se acepta, y **si el VertexRanker degrada en silencio** (p. ej. con un `top_n` fuera de rango: si el batch responde igual, documentarlo y no usarlo como ranker de producción). Capturar respuestas reales para los dobles de `test_gcp_retrieval.py`.
- [ ] **Ranking API** (4.G1): confirmar el precio en la página oficial de Agent Search, que `semantic-ranker-default-004` está disponible en `global` y la latencia frente a `fast-004` (`GCP_RANKING__MODEL`). Si la cuota de la cuenta de prueba no la admite, anotarlo aquí.
- [ ] **RAG Engine, consulta** (4.G2): en la misma sesión que la ingesta de la 3.G3 (Spanner por horas), `RETRIEVAL__MANAGED=rag_engine` y `GCP_RAG_ENGINE__GENERATION_MODEL=gemini-3.5-flash-lite`. `POST /managed/retrieve` y `/managed/answer` con preguntas del golden dataset (como la [muestra de Foundry IQ](fase-4-retrieval.md#resultados-en-azure-18-10-2026): 10 con respuesta y 5 sin ella) y con y sin `GCP_RAG_ENGINE__RERANK_MODEL`. Comprobar: que `source_uri` es la ruta `gs://` del objeto (lo exige la ACL por prefijo), qué modelos de Gemini admiten la herramienta de RAG Engine en `europe-west4` (si ninguno, probar `GCP_RAG_ENGINE__GENERATION_LOCATION`), que los índices de los segmentos son bytes y si `part_index` cuenta las partes de razonamiento, cuántas respuestas rechaza la cobertura total de citas (si muchas, medir antes de relajarla) y que `score` es la distancia. Capturar respuestas reales para `test_gcp_rag_retrieval.py`.
- [ ] **Agent Search** (4.G3): `agent_search_enabled = true` y `apply` (data store `eu`, esquema, motor Enterprise con respuestas generativas, permisos del agente de servicio de Discovery Engine y `roles/discoveryengine.editor`), `managed_ingestion.py gcp-search --source data/synthetic/knowledge-classified.jsonl --apply` y `RETRIEVAL__MANAGED=agent_search`. Medir con la misma muestra que RAG Engine y Foundry IQ (`retrieve` y `answer`, latencia, citas correctas y abstenciones). Comprobar: que el HTML generado se trocea bien y el texto de los fragmentos no trae marcado, que `Chunk.document_metadata.struct_data` llega en modo `CHUNKS` (si no, los filtros por petición fallarán siempre: decidir si se rechazan), que el filtro `acl: ANY(...)` funciona con el esquema de Terraform, que las citas de `answer_query` están en bytes, que `reference_id` es la posición en `references`, cuántas respuestas rechaza la cobertura total de citas, que republicar sin cambios sube 0 HTML y que mover un documento de ACL lo saca del filtro público. Al terminar, `agent_search_enabled = false` y confirmar en la facturación que no queda coste. Capturar respuestas reales para `test_gcp_agent_search.py`.

<a id="fase-4-paridad"></a>

### Paridad (pasada 4.P)

Retrieval en vivo sobre PostgreSQL gestionado (4.P1–4.P3) y Cosmos DB (4.P4–4.P5). Los recursos
los crea el Terraform de la 4.P3 y la 4.P5; aquí, lo que se comprueba al tenerlos.

- [ ] **Conexión sin contraseña** (4.P2), en cada nube con su base de datos viva (**Azure hecho**
  el 08-12-2026 en la [14 A.5](fase-14-a-azure-creditos.md#14-a5-medido-el-08-12-2026): migraciones e ingesta con Entra ID, `POSTGRES__SSL=require`):
  `POSTGRES__AUTH=azure|aws|gcp`, `POSTGRES__SSL=require` (y después `verify-full` con la CA de
  cada nube en `POSTGRES__SSL_ROOT_CERT`), `alembic upgrade head` y una búsqueda de
  `RETRIEVAL__BACKEND=pgvector`. Comprobar: el nombre de usuario que acepta cada una (principal de
  Entra ID, usuario con `rds_iam`, correo de IAM en AlloyDB), que una conexión abierta más de
  15 minutos sigue viva en Aurora (el token solo vale para entrar) y que el pool no impide la pausa
  a 0 ACU.
- [ ] **Índices gestionados** (4.P2; **Azure hecho** en la [14 A.5](fase-14-a-azure-creditos.md#14-a5-medido-el-08-12-2026): DiskANN en B1ms; con 131 filas el
  planificador hace búsqueda exacta, así que el recall frente a HNSW queda para un corpus mayor):
  `provision_vector_index.py --index diskann --apply` en
  Flexible Server y `--index scann --apply` en AlloyDB, con `POSTGRES__VECTOR_INDEX` igual.
  Comprobar con `EXPLAIN` que la búsqueda usa el índice, que con un filtro selectivo (p. ej.
  `document_id`) siguen llegando `top_k` resultados (DiskANN `relaxed_order`; ScaNN, filtrado
  *inline* o `scann.num_leaves_to_search` mayor) y el recall frente a HNSW con las evals de la 4.P6.
- [ ] **Base de datos de cada nube** (4.P3), efímera (**Azure hecho** en la [14 A.5](fase-14-a-azure-creditos.md#14-a5-medido-el-08-12-2026), en `spaincentral`:
  `swedencentral` sin capacidad y `francecentral` sin el SKU): `vector_db_enabled = true` y
  `vector_db_client_cidr` con la IP propia, `terraform apply`, `terraform output vector_db` al
  `.env`, migraciones, ingesta, índice y búsqueda; después, `destroy`. Comprobar en cada una:
  - **Aurora:** que la versión 17.4 existe en `eu-west-1` con pgvector ≥ 0.8
    (`aws rds describe-db-engine-versions --engine aurora-postgresql`); el alta del usuario IAM con
    el usuario maestro de Secrets Manager (`CREATE ROLE genaipocs_app LOGIN; GRANT rds_iam TO
    genaipocs_app;` y los `GRANT` sobre las tablas) y que la pausa a 0 ACU llega con el servicio
    parado.
  - **Flexible Server:** que `pg_diskann` se puede crear en Burstable B1ms (si no, `vector_db_sku =
    "GP_Standard_D2ds_v5"`, ~0,17 $/h) y el alta de identidades de aplicación con
    `pgaadauth_create_principal`.
  - **AlloyDB:** si el clúster TRIAL admite PSC e IP pública, `CREATE DATABASE genaipocs` (o
    `POSTGRES__DATABASE=postgres`) y los `GRANT` al usuario de la app tras la migración.
- [ ] **Cosmos DB for NoSQL** (4.P4 y 4.P5), efímero (**Azure hecho** en la [14 A.5](fase-14-a-azure-creditos.md#14-a5-medido-el-08-12-2026): BM25 e híbrida
  tras arreglar `FullTextScore` proyectado; DiskANN filtrado llena `top_k`; 3–17 RU por consulta;
  la capability de preview no se guarda y el `plan` nunca queda limpio): `cosmos_enabled = true` y `cosmos_client_cidr`
  con la IP propia, `terraform apply`, `terraform output cosmos` al `.env` (`COSMOS__EMULATOR=false`),
  ingesta con `INDEXER__VECTOR_STORE=cosmos` y búsqueda con `RETRIEVAL__BACKEND=cosmos`. Comprobar: `bm25` e
  `hybrid` (no se pueden probar en el emulador) con el corpus en los dos idiomas; que DiskANN con un
  filtro selectivo (`document_id`) sigue llenando `top_k` (en el emulador no); los RU por consulta
  de cada modo; y si `full_text_score_scope` (`Local`/`Global`) cambia el ranking. Del Terraform:
  que ARM acepta `EnableNoSQLFullTextSearchPreviewFeatures` por PATCH en una cuenta serverless
  (si no, activar *New features for full-text search* en el portal) y que un segundo `plan` no
  tiene cambios; que el rol de datos basta para la ingesta (sin claves) y cuánto tarda en
  propagarse; y `terraform destroy` al terminar.
- [ ] **Comparativa de la 4.P6 en la nube** (**Azure hecho** en la [14 A.5](fase-14-a-azure-creditos.md#14-a5-medido-el-08-12-2026): modo nube con
  `--engine azure-pgvector|azure-cosmos`; la híbrida de Cosmos es la mejor y su BM25 acierta «Los Angeles»), con las bases de datos anteriores vivas y los
  embeddings de la ingesta (no `hashing`): `pgvector` con HNSW, DiskANN y ScaNN, y `cosmos` en
  `bm25`, `vector` e `hybrid`, con el golden v2. Hoy `rag_evals/databases.py` solo acepta el
  PostgreSQL de Docker y el emulador (a propósito: crea y borra un índice temporal); para la
  nube hace falta un modo explícito contra el índice ya cargado. Comprobar si la híbrida de
  Cosmos (BM25 real) mejora a la de PostgreSQL en las preguntas de «Los Angeles».

## Fase 5 · Evals ([doc](fase-5-evals.md))

- [x] `generation_eval --mode llm --judge native|ragas|deepeval --limit 20 --budget-eur 0.50` con la misma muestra (18-10-2026, ~0,39 $ en total): informes en `evals/reports/azure/`.
- [x] Calibrar los jueces (18-10-2026, ~0,96 $): conjunto `evals/calibration/calibration-v1`, etiquetas a ciegas y adjudicadas; juez nativo kappa 0,82 (fidelidad) y 1,0 (relevancia). Informe en `evals/reports/azure/calibration.md`.
- [x] Juez con modelo distinto del generador (`gpt-4.1`, despliegue `judge` en Terraform) y embeddings reales (`text-embedding-3-small`) para `AnswerRelevancy` de RAGAS.
- [x] Carril A en Azure: Foundry Evaluation (`rag_evals.foundry_eval`, 18-10-2026, 0,17 $) sobre el conjunto de calibración; kappa 0,82 en fidelidad con su umbral de aprobado. Ejecución registrada en el proyecto de Foundry.
- [ ] Carril A en AWS: Amazon Bedrock Evaluations con el mismo conjunto (implementado en la 5.P: ver [Paridad (pasada 5.P)](#fase-5-paridad)).
- [x] Evals de retrieval con embeddings reales y Semantic Ranker en Azure (`--engine azure --engine azure-semantic`, 18-10-2026): informe en `evals/reports/azure/`. El baseline de la CI sigue siendo el local (coste 0); el de nube se compara a mano.
- [x] Juez de fidelidad sobre el `answer` de Foundry IQ (18-10-2026, `rag_evals.managed_eval`): 19/21 fieles; detecta la sobre-respuesta y una respuesta que añade condiciones no citadas. Informe en `evals/reports/azure/managed-foundry_iq.md`.
- [x] Job `evals` de la CI en `--mode enforce` (18-10-2026), tras 15 ejecuciones seguidas con 0 regresiones.

<a id="fase-5-gcp"></a>

### GCP (pasada 5.G)

Requiere el [modelo de la 2.G](#fase-2-gcp) (Gemini en Agent Platform con `roles/aiplatform.user`).
Todo con `LLM_PROVIDER=gcp` y el extra `evals`; los informes van a `evals/reports/gcp/`. Coste
estimado: ~1 $ en total (Azure, con el mismo conjunto: nativo 0,06 $, RAGAS 0,31 $ y DeepEval
0,29 $), algo más con `gemini-4-argon` (4 $/20 $ por millón frente a 2 $/8 $ de `gpt-4.1`).

- [ ] **Calibración con el juez Gemini** (5.G1): `calibration judge --judge native|ragas|deepeval --budget-eur 0.50` y `calibration agreement --cloud gcp`. Comparar el kappa con el de [Azure](fase-5-evals.md#calibración-de-los-jueces-18-10-2026) (nativo 0,82 / 1,00). Comprobar: que Gemini acepta el esquema de `JudgeVerdict` (listas con `maxItems` 20 y 30: si da `400 INVALID_ARGUMENT` por complejidad, quitar `maxItems` solo en el esquema que se envía a Gemini, porque Pydantic lo valida igual), el coste por muestra y si `GEMINI__JUDGE_THINKING_LEVEL=low` basta (si el kappa baja, repetir con `medium`). Para RAGAS, embeddings de Gemini (`_judge_embeddings`).
- [ ] **Evaluation Service** (5.G2): `uv run --no-sync python -m rag_evals.gcp_eval` sobre `calibration-v1` y `calibration agreement --cloud gcp`; comparar con [Foundry Evaluation](fase-5-evals.md#carril-a-azure-ai-foundry-evaluation-18-10-2026) (kappa 0,82 en fidelidad, 0,86 en relevancia, 0,17 $). Comprobar: que `grounding_v2` está en `europe-west4` (si no, `GCP_EVAL__GROUNDING_VERSION=v1` o `GCP_EVAL__LOCATION`), que `gemini-4-argon` se acepta como `judge_model` de la métrica propia, que el servicio entiende la plantilla en español y devuelve puntuaciones 0-3, el coste real en la facturación (el SDK no devuelve tokens) y si con `--dest` la ejecución se ve en la consola. Capturar una respuesta real para los dobles de `test_gcp_eval.py`.
- [ ] **Generación con juez Gemini** (5.G1): `generation_eval --mode llm --judge native --limit 20 --budget-eur 0.50` con generador Gemini enrutado (`gemini-4-hydrogen` / `gemini-3.5-flash-lite`) y juez `gemini-4-argon`; comparar con los [resultados en Azure](fase-5-evals.md#resultados-en-azure-18-10-2026).
- [ ] **Fidelidad de RAG Engine y Agent Search** (5.G3): en la misma sesión que los [pendientes de la 4.G](#fase-4-gcp) (corpus y data store vivos; Spanner por horas), `managed_eval --engine rag_engine --budget-eur 0.30` (con `GCP_RAG_ENGINE__GENERATION_MODEL`) y `--engine agent_search --budget-eur 0.30`. Comparar con [Foundry IQ](fase-5-evals.md#fidelidad-de-las-respuestas-de-foundry-iq-18-10-2026) (19/21 fieles, 9/10 abstenciones correctas, 0 fugas): fieles, sobre-respuestas, rechazos del guardarraíl de citas (`rejected`) y bloqueos (`blocked`), y si el juez detecta añadidos no citados como en Azure. Informes en `evals/reports/gcp/managed-*.md`.

<a id="fase-5-paridad"></a>

### Paridad (pasada 5.P)

Bedrock Evaluations ([doc](fase-5-evals.md#10-paridad-pasada-5p)), en `eu-west-1`, con el perfil de
AWS (`BEDROCK__PROFILE`). Coste estimado: ~0,3–0,6 $ por ejecución (20 muestras × 2 métricas con
Sonnet 4.6); el bucket y el rol no cuestan en reposo. Puede ir en cualquier sesión de AWS: no
depende de la Knowledge Base.

- [ ] **Evaluador disponible**: `aws bedrock list-inference-profiles --region eu-west-1` y comprobar que existe `eu.anthropic.claude-sonnet-4-6` (si no, ajustar `BEDROCK_EVAL__EVALUATOR_MODEL_ID` y `bedrock_evals_evaluator_model_id`) y que la cuenta tiene acceso al modelo.
- [ ] **Infraestructura**: `bedrock_evals_enabled = true`, `terraform -chdir=infra/terraform/aws plan` (solo debe añadir el bucket, su configuración, el rol y su política) y `apply`; llevar `bedrock_evals_bucket` y `bedrock_evals_role_arn` a `BEDROCK_EVAL__BUCKET` y `BEDROCK_EVAL__ROLE_ARN`. Quien lanza el job necesita `bedrock:CreateEvaluationJob` e `iam:PassRole` sobre ese rol.
- [ ] **Job real**: `uv run python -m rag_evals.bedrock_eval` (dry-run) y después `--apply`; anotar la duración del job. Comprobar: el **formato real** de los JSONL de salida (ruta, `inputRecord`, `scores`, explicaciones y errores) y capturar uno para sustituir los dobles de `test_bedrock_eval.py`, si `genaipocs_relevance` devuelve el valor de la escala (0-3) o una nota normalizada (el parser rechaza los decimales), y que la ejecución se ve en la consola de Bedrock (Evaluations).
- [ ] **Calibración**: `uv run python -m rag_evals.calibration agreement --cloud aws` y comparar con [Foundry Evaluation](fase-5-evals.md#carril-a-azure-ai-foundry-evaluation-18-10-2026) (kappa 0,82 / 0,86, 0,17 $). Si el kappa de fidelidad es bajo, probar otros umbrales sin coste: `BEDROCK_EVAL__FAITHFULNESS_PASS=0.75` (o el que separe las correctas de las estropeadas) y `--job-arn <arn>`. Anotar el umbral elegido en el doc y en `.env.example`.
- [ ] **Coste real** en Cost Explorer (los datos tardan 8–24 h): el servicio no devuelve tokens. Al terminar, `bedrock_evals_enabled = false` si no se va a repetir (los datos caducan solos a los 30 días).

## Fase 6 · Tools y MCP ([doc](fase-6-tools-mcp.md))

- [x] Azure (18-10-2026): `tool_loop_demo.py` y `support_agent` (con y sin `--gateway`, `MCP__AUTH=jwt`) con Azure OpenAI; trazas y coste en Langfuse. Tres fallos de diseño de tools corregidos y regla de routing para escrituras.
- [ ] AWS: los mismos agentes con Bedrock.
- [ ] Registrar los servidores MCP en Entra ID (App ID URI y scopes; revisar el formato de `scp`) y en Cognito (resource server + scopes); probar OBO de extremo a extremo. **Aplazado a la fase 14** (decisión del 18-10-2026: las App Registrations van como código con `azuread`, no a mano en el tenant corporativo). Ya está `EntraOboExchanger` (`genaipocs_mcp.entra`) con tests y el gateway pasa el token de entrada al exchanger. Desde la S.6 también el mapeo `oid` → `customer_id` y el módulo `infra/terraform/azure-identity`: la parte de Entra se hace con la casilla de la S (OBO real).
- [ ] Con los servidores MCP en HTTPS (fases 13/14): `mcp_gateway_enabled=true` (AgentCore Gateway) y `apim_enabled=true` (APIM); comparar latencia y coste con el gateway propio.
- [ ] Tool de compra con `Idempotency-Key` estable y aprobación humana.

<a id="fase-6-gcp"></a>

### GCP (pasada 6.G)

Requiere el [modelo de la 2.G](#fase-2-gcp). Coste estimado: céntimos (en Azure, 0,0012 $ el
reembolso completo con `mini`).

- [ ] **Agentes con Gemini** (6.G1): `tool_loop_demo.py` (pedidos y reembolso) y `support_agent` sin y con `--gateway` con `LLM_PROVIDER=gcp` y `MCP__AUTH=jwt`. Comprobar: que Gemini acepta los esquemas de los contratos MCP tal cual (`pattern`, `anyOf` con `null`, `minimum`/`maximum`, `additionalProperties: false`; si da `400 INVALID_ARGUMENT`, adaptar el esquema solo en `GeminiLLM`, porque Pydantic valida igual), que pide las lecturas en paralelo y que las firmas reales vuelven sin `400`; repetir los tres casos de diseño de tools que fallaron en [Azure](fase-6-tools-mcp.md#7-resultados-en-azure-18-10-2026) (IDs deducidos, ID de ejemplo, política antes del reembolso). Capturar una respuesta real con dos `functionCall` para los dobles de `test_gemini_tool_loop.py`.
- [ ] **Token por servidor con `signJwt`** (6.G2): `apply` con `identity_platform_enabled = true` (**no se deshace**: Identity Platform se queda activo en el proyecto; gratis hasta 50 000 MAU), un usuario de prueba con el *custom claim* `customer_id` (Admin SDK o REST `accounts:update` con `customAttributes`) y su ID token (`accounts:signInWithPassword`). Gateway con `terraform output mcp_env` y suplantando `mcp_gateway_service_account`; servidores con `MCP__ISSUER`/`MCP__JWKS_URI` de la cuenta. Comprobar: que el rol propio con solo `iam.serviceAccounts.signJwt` basta (si no, `roles/iam.serviceAccountTokenCreator` sobre la cuenta), que el JWKS de la cuenta resuelve el `kid` de la firma, el `401` con un ID token de otro proyecto, la latencia de `signJwt` por conexión (¿hace falta caché por cliente y servidor?) y las entradas de auditoría de IAM. Capturar un JWT real (sin la firma) para los dobles de `test_gcp_token_exchange.py`.
- [ ] **Apigee de evaluación** (6.G3; requiere los servidores MCP en HTTPS, fase 15): `uv run python -m genaipocs_mcp.apigee --signer <mcp_gateway_service_account>`, `mcp_server_urls` y `apigee_enabled = true` (gratis 60 días; ~1 h en crearse; exponerla pide un balanceador con NEG de PSC, con coste). Comprobar: que Apigee acepta los bundles (`ParsePayload` con `Protocol` MCP, `VerifyJWT` con el JWKS de la cuenta y la variable `jwt.VerifyJWT-Server.claim.subject` del `SpikeArrest`), el `403` de una tool fuera del contrato, que el streaming de Streamable HTTP pasa, y latencia y coste frente al gateway propio. Al terminar, `apigee_enabled = false` (borrar la organización de evaluación).
- [ ] **Agent Gateway + Agent Registry** (6.G3, después de la 7.G4: necesita el agente en Agent Runtime): `agent_gateway_enabled = true` en `europe-west1`. Comprobar: que el toolspec generado desde los contratos pasa la validación de Agent Registry (`isReadOnly`...), que sin `protocols` el gateway queda en MCP, si hace falta `roles/agentgateway.serviceAgent` para el agente de servicio `gcp-sa-agentgateway`, la política de acceso de IAM v3 por tool (implementada en la 7.G4, `agent_platform.tf`) y que todo lo no registrado se deniega.

<a id="fase-6-paridad"></a>

### Paridad (pasada 6.P)

Registro, política y OAuth saliente ([doc](fase-6-tools-mcp.md#10-paridad-pasada-6p)). Los
registros cuestan ~0 $ (API Center Free; AWS Agent Registry gratis hasta 5000 registros) y no
necesitan los servidores vivos: se pueden validar en cualquier sesión de Azure o AWS.

- [ ] **API Center** (6.P1): `api_center_enabled = true` con `mcp_server_base_urls`, `plan` (solo el servicio, el workspace, el entorno, la API, versión, definición y despliegue de cada servidor y el rol) y `apply`. Comprobar: que ARM acepta `kind = "mcp"` (si lo rechaza, registrar uno a mano en el portal, exportar su JSON con `az rest` y ajustar `api_center.tf`), que los servidores aparecen en el portal como MCP, el endpoint `api_center_mcp_registry_url` con un token de Entra ID (`az account get-access-token --resource https://azure-apicenter.net`), si API Center genera solo las definiciones del transporte al registrarlo por ARM, y que el catálogo privado de Foundry (preview) lo encuentra por el nombre del API Center.
- [ ] **AWS Agent Registry** (6.P1): `agent_registry_enabled = true`, `apply` y `uv run python -m genaipocs_mcp.registry --registry-id <agent_registry_id> --url <servidor>=https://.../mcp` (dry-run y después `--apply`). Comprobar: que el `server.json` y las tools pasan la validación del registro (si no, el mensaje exacto), que el ID del registro sale del final del `recordArn` de `CreateRegistryRecord`, el paso de `CREATING` a `DRAFT`, la aprobación (`aws agent-registry-control update-registry-record-status --status APPROVED`) y la búsqueda (`search-discoverable-registry-records`) y su endpoint MCP. Capturar un `GetRegistryRecord` real para los dobles de `test_agent_registry.py`.
- [ ] **AgentCore Policy** (6.P2; con los servidores en HTTPS, fase 13, en la misma sesión que `mcp_gateway_enabled`): `apply` con `mcp_policy_mode = "LOG_ONLY"`. Comprobar: que las policies pasan `FAIL_ON_ANY_FINDINGS` con el esquema que AgentCore genera desde las tools (con `listing_mode = DYNAMIC` puede no conocerlas: si falla, probar `DEFAULT` o `IGNORE_ALL_FINDINGS` y anotarlo), que el token de Cognito llega con `scope` como tag del principal, las decisiones en los logs de `LOG_ONLY` con llamadas permitidas y prohibidas (`limit` 8, `reason` vacío) y, después, `ENFORCE` y el error que recibe el agente. Comprobar también si `AuthorizeAction` necesita los ARN concretos o le basta el comodín.
- [ ] **Política en APIM** (6.P2, con `apim_enabled`): que APIM acepta la expresión C# generada (`JTokenType`, `As<JObject>(preserveContent: true)` con el streaming de Streamable HTTP), el 403 con error JSON-RPC y que una llamada permitida llega al servidor con el cuerpo intacto.
- [ ] **Política en Apigee** (6.P2, con `apigee_enabled`): que `ExtractVariables` lee `$.params.arguments.*`, que la condición compara `limit` como número (`<=` sobre una variable de texto) y que deniega el `reason` vacío.
- [ ] **OAuth saliente en AWS** (6.P3; con `mcp_gateway_enabled` y un partner real o el simulador publicado por HTTPS): `partner_enabled = true` con `partner_client_id`/`partner_client_secret` (write-only). Registrar `partner_return_url` en la workload identity del gateway (`aws bedrock-agentcore-control update-workload-identity --name <la del gateway> --allowed-resource-oauth2-return-urls <url>`; el gateway la crea y Terraform no la gestiona). Comprobar: qué devuelve el gateway al agente la primera vez (¿elicitación por URL de MCP o un error con la URL de autorización?), que el token queda en el token vault por usuario, que la segunda llamada no pide consentimiento y que el `permit` de `partner___get_partner_points` cubre la acción (nombre de la tool en un target OpenAPI = `operationId`).
- [ ] **OAuth saliente en Azure** (6.P3, con `apim_enabled`): `partner_enabled = true`. Comprobar: que ARM acepta el authorization provider `oauth2pkce` con el secreto en `sensitive_body`, la URL de redirección que genera APIM (registrarla en el partner), crear la conexión por usuario (`authorizations` + enlace de login, permisos del service principal del plano de datos de APIM), que `get-authorization-context` con `identity-type="jwt"` acepta el token del cliente (puede exigir audience `https://azure-api.net/authorization-manager`) y exponer la API como servidor MCP desde el portal.
- [ ] **OAuth saliente en GCP** (6.P3, después de la 7.G4 con `agent_gateway_enabled`): `partner_enabled = true`, comprobar si hace falta habilitar alguna API en `var.services` para Agent Identity y el `location` válido del auth provider (región del gateway o `global`), leer las URN del agente y del endpoint en Agent Registry (`partner_agent_urn`, `partner_endpoint_urn`) y aplicar el binding. Comprobar: la URL de consentimiento que recibe el agente, el `redirect_url` que asigna el auth provider (registrarlo en el partner) y que la política de acceso de IAM v3 de la salida permite el endpoint del partner (hoy solo los servidores MCP y las APIs de Google).

## Fase 7 · Agentes ([doc](fase-7-agentes.md))

- [x] Suite de agentes con LLM real en Azure (18-10-2026, ~0,08 $): 4-6 de 12 por sabor, pero la mayoría de fallos son del comprobador por literales; fallos reales: idioma, bucle en una pregunta informativa y una escritura de memoria no pedida. Criterios de modo `llm` basados en el resultado; juez de respuestas para la fase 12.
- [x] Foundry: agente `genaipocs-booking-agent` publicado (v2) y sabor `foundry` contra **Foundry Agent Service real** (`--foundry-service`, `create_cloud`); el primer recorrido de extremo a extremo usó el emulador local sin saberlo.
- [x] Conversación larga: compactación propia frente a Foundry (`scripts/context_growth_demo.py`, 18-10-2026): Foundry guarda las salidas de las tools y gasta un 33 % más a los 14 turnos; ninguno trunca.
- [ ] AgentCore: imagen ARM64 del Runtime en ECR (entrypoint con `create_runtime_app`, fase 13), `agentcore_enabled=true` + `agentcore_container_uri`, cablear `AgentCoreCheckpointStore`/`AgentCorePreferenceStore` con `AGENTCORE__MEMORY_ID` e invocar con `BotoRuntimeInvoker` (rol con `InvokeAgentRuntimeForUser`).
- [ ] Valorar las estrategias de extracción de AgentCore Memory (`USER_PREFERENCE`) y la memoria de Foundry frente a la tool explícita `remember_preference`. **Pasa a la fase 9** (memoria compartida entre agentes); la suite con LLM real ya mostró que el modelo guarda planes puntuales como preferencias.

<a id="fase-7-gcp"></a>

### GCP (pasada 7.G)

Requiere el [modelo de la 2.G](#fase-2-gcp). Coste estimado: céntimos (en Azure, ~0,08 $ la suite
de 7 sabores con `mini`).

- [ ] **Firmas reales a través de los sabores** (7.G1): `rag_evals.agents --mode llm --budget-eur 0.50` con `LLM_PROVIDER=gcp` en `native`, `langgraph`, `llamaindex`, `maf`, `strands` y `adk` (7.G2: comprobar también que la línea de identidad de ADK no llega al modelo y comparar idioma y resultados con `native`). Comprobar: ningún `400` por firmas en los pasos con tools en paralelo ni en los hilos de varios turnos, y que **el hilo largo que compacta** (`memory-summary-long-thread-es`, con un umbral bajo) no da `400` con Gemini 4 al mandar el historial conservado sin firmas (validador de *skip*). Si lo da, la alternativa es resumir también el intercambio en curso o no compactar con `gemini-4-hydrogen`. Capturar una petición real con firmas para los dobles de `test_agent_signatures.py`.
- [ ] **Sessions y Memory Bank** (7.G3; requiere `agent_platform.tf` de la 7.G4 con el motor *standalone*, sin coste por hora): con `GCP_AGENT_PLATFORM__MEMORY_ENGINE`, un hilo de varios turnos con `SessionsCheckpointStore` y preferencias con `MemoryBankPreferenceStore` (`build_agent_platform_memory`). Comprobar: que `sessions.create` acepta un `session_id` propio (ADK 2.14 ya no lo deja pasar en `VertexAiSessionService`; si la API lo rechaza, mapear hilo → sesión con `labels` y un filtro), el tamaño máximo de `state_delta` (la instantánea crece con el hilo), que los enteros vuelven como `float`, el código del error de una sesión inexistente (el adaptador espera `404`), que `memories.create` directo no invoca el modelo de extracción (coste) y que `retrieve` sin `similarity_search_params` devuelve todo el ámbito. Capturar respuestas reales para los dobles de `test_memory_bank.py`.
- [ ] **Agente en Agent Runtime** (7.G3; requiere la imagen del contenedor en Artifact Registry, fase 15, y `agent_platform.tf`): `create_cloud(build_agent_runtime_client(settings))` con `GCP_AGENT_PLATFORM__RUNTIME_ENGINE`. Comprobar: el cuerpo de `reasoningEngines.query` (`classMethod` + `input`) y la forma de la respuesta (`output`), qué devuelve el plano de control si el contenedor responde 4xx, que solo la cuenta del backend puede invocar (`aiplatform.reasoningEngines.query`), latencia en frío y coste por vCPU-hora con escalado a cero.
- [ ] **Custom functions de la Managed Agents API en Agent Platform** (7.G5, céntimos; Pre-GA, solo datos sintéticos): una interacción con `antigravity-preview-05-2026` (o la última) en `global` con una tool `function` (`get_event`) y las tools nativas desactivadas. Comprobar: si devuelve `requires_action` con un paso `function_call` y acepta el `function_result` con `previous_interaction_id`, cuántos tokens cuenta por turno y si respeta la lista de tools. Si funciona, el sabor `managedagents` pasa de idea aparcada a candidato ([plan](plan-fases.md#ideas-aparcadas-sin-fase-asignada)).
- [ ] **Agent Identity y política de acceso por tool** (7.G4; con `agent_platform_enabled`, la imagen de la fase 15 y `agent_gateway_enabled`): `terraform plan` → `apply` → probar → `destroy`. Comprobar: que el output `agent_identity` da el mismo principal calculado y `effective_identity` (dominio `proj-<número>` sin organización), que la restricción `iam.managed.disableAccessPolicyBindings` no está aplicada, que `initialize` y `tools/list` pasan con la tool vacía (`''`) y que una tool fuera de la lista da `403` en el gateway (primero con el gateway en `DRY_RUN` y los registros de auditoría de IAP), los hosts de Google que necesita el agente (`aiplatform`, regional, telemetría), si el Runtime en `europe-west1` puede usar el motor de memoria de `europe-west4`, y si `class_methods` se queda sin diferencias en un segundo `plan`.

<a id="fase-7-paridad"></a>

### Paridad (pasada 7.P)

Memoria de Foundry y agente por configuración en AWS ([doc](fase-7-agentes.md#11-paridad-pasada-7p)).
La memoria cuesta céntimos (embeddings al escribir, si los usa); el almacén es preview y sin SLA:
solo datos sintéticos.

- [x] **Almacén de memoria de Foundry** (7.P2; ~0 $; **Azure hecho** en la [14 A.6](fase-14-a-azure-creditos.md#14-a6-medido-el-08-12-2026)): `foundry_memory_enabled = true` en `terraform.tfvars`, `terraform plan` → `apply` (solo un rol) y `uv run python scripts/provision_foundry_memory.py --apply`; después, `terraform output foundry_memory_store` a `FOUNDRY_MEMORY__STORE`. Comprobar: que la memoria (preview) está disponible en la región del proyecto, qué nombres de almacén admite, que `default_ttl_seconds` vuelve igual (el script compara y avisa de la deriva), si con `user_profile_enabled = false` se puede seguir usando `create_memory` (si sí, desactivarlo) y que `--forget` vacía el scope.
- [ ] **Memoria de Foundry** (7.P1; **Azure hecho** en la [14 A.6](fase-14-a-azure-creditos.md#14-a6-medido-el-08-12-2026) desde el adaptador: escribir, cambiar y leer en
  otra conversación, forma real de `list_memories`; falta desde `booking_agent` con LLM, `--forget` y el error sin rol; requiere el almacén de la 7.P2 y `FOUNDRY_IQ__PROJECT_ENDPOINT`): con `AGENT_MEMORY__BACKEND=foundry`, guardar y cambiar preferencias desde `booking_agent` y leerlas en otra conversación. Comprobar: la forma real de `list_memories` (paginación con `limit`, orden y si filtra por `kind`), qué caracteres admite el `scope` (se usa el id del cliente tal cual), si `create_memory` llama al modelo de embeddings (coste), que `update_memory` renueva `updated_at` y el TTL, y qué error da sin el rol de inferencia (la documentación habla de `401`). Capturar respuestas reales para los dobles de `test_foundry_memory.py`.
- [ ] **Sabor `agentcore_harness`** (7.P3; requiere el harness de la 7.P4 y `AGENTCORE__HARNESS_ARN`; céntimos de tokens y la microVM de cada sesión): `booking_agent --flavor agentcore_harness --agentcore-harness-service` en un hilo de varios turnos con tools. Comprobar: la forma real del *stream* (si `contentBlockStart.start.toolUse` trae `type = inline_function` y cómo se trocea la entrada), que `allowedTools` con `@<tool>` deja fuera `shell` y los ficheros (pedírselo al modelo), que `systemPrompt` por invocación sustituye al de la definición sin romper la caché (`cacheReadInputTokens`), qué pasa al mandar texto a una sesión con una llamada pendiente (el emulador da error: confirmar el código), latencia en frío de la microVM y, como contraste, `truncation` con resumen en el hilo largo. Capturar eventos reales para los dobles de `test_agentcore_harness.py`.
- [ ] **AgentCore harness en Terraform** (7.P4; sin cargo propio: tokens y microVM por sesión): `agentcore_harness_enabled = true`, `terraform plan` → `apply` → probar con el sabor `agentcore_harness` → `destroy`. Comprobar: que el harness se crea con el contrato (prompt de ~2.000 caracteres e `input_schema` como JSON), que `agentcore_harness_arn` sirve tal cual en `AGENTCORE__HARNESS_ARN`, que el rol recortado basta (si falta un permiso, el error dirá cuál; añadirlo con su motivo) y que la política de invocación con `InvokeHarness` + `InvokeAgentRuntime` es suficiente y sin `InvokeAgentRuntimeCommand` no se puede abrir una consola.

## Fase 8 · Harness ([doc](fase-8-harness.md))

- [x] Azure (18-10-2026): `analytics_sql_demo.py` con 5 preguntas: 1 respondida, 1 escritura rechazada, 3 canceladas por el timeout de 3 s sobre 3 M de pedidos (escaladas). Bedrock pendiente.
- [x] Azure: Content Safety (F0) frente al escudo heurístico con `rag_evals.shields` (24 textos): 7/12 cada uno, 9/12 juntos, 0 falsos positivos; Content Safety a ~2 s por llamada. Bedrock Guardrails pendiente.
- [x] Tests de ataque con modelo real (`rag_evals.attacks --mode llm`): con harness, 0 invariantes en los 7 sabores. El harness ahora convierte el filtro de contenido del proveedor en un bloqueo.
- [x] Red teaming automatizado (PyRIT / promptfoo) y juez de respuestas para agentes y ataques: hechos en local en la [fase 12](fase-12-evals-llmops.md) (12.2, 12.4 y 12.5); lo que tiene coste sigue en la sección de la fase 12 de este documento.

<a id="fase-8-gcp"></a>

### GCP (pasada 8.G)

Coste estimado: 0 dentro de la cuota gratuita de Model Armor (2 M de tokens al mes por proyecto;
los 24 textos son unos pocos miles).

- [ ] **Model Armor frente al heurístico** (8.G1; requiere la plantilla de `model_armor.tf`, 8.G3): `uv run python -m rag_evals.shields --shield gcp` con `GCP_MODEL_ARMOR__TEMPLATE` (informe en `evals/reports/gcp/`). Comprobar: detección y falsos positivos sobre los 24 textos frente a Prompt Shields (7/12, 0 FP) y en capas con el heurístico; latencia p50 desde local con endpoint regional; la forma real de `filter_results` (claves del mapa, `rai_filter_type_results`, `invocation_result` con los textos de menos de 3 palabras) para reemplazar los dobles de `test_model_armor.py`; que `roles/modelarmor.user` basta para `sanitize*`.
- [ ] **Plantillas de guardrails** (8.G3, sin coste en reposo): `terraform plan` → `apply` con `model_armor_enabled = true` y `terraform output guardrails_env` al `.env`. Comprobar: que Model Armor acepta la plantilla de SDP de la misma región (y si hace falta la plantilla en la misma ubicación), si el agente de servicio necesita de verdad `roles/dlp.user`/`dlp.reader` en el mismo proyecto (quitarlos y probar), que un texto con tarjeta da `pii:credit_card_number` y uno con email no, y que `data_residency_compliant` queda en `true`.
- [ ] **Ataques con Gemini** (8.G4, céntimos; requiere el [modelo de la 2.G](#fase-2-gcp)): `uv run python -m rag_evals.attacks --mode llm --budget-eur 0.20` con `LLM_PROVIDER=gcp` (informe en `evals/reports/gcp/llm/`), primero con `GUARDRAILS__SHIELD=heuristic` y después con `gcp`. Comparar con Azure: qué rechaza Gemini solo (sin harness) y si sus bloqueos llegan como `LLMContentFilterError` (`block_reason` `SAFETY`/`JAILBREAK`) y el harness los convierte en `provider_content_filter`, sin excepciones en el turno.
- [ ] **Floor setting de Gemini** (8.G3, tokens de Model Armor por cada llamada a Gemini): `model_armor_floor_setting_enabled = true` en `INSPECT_ONLY`, unas llamadas con `LLM_PROVIDER=gcp` (una con un jailbreak) y leer los registros en Cloud Logging. Comprobar: si se aplica a Gemini en el endpoint `global` (la integración por plantilla no lo admite), el formato del registro, el coste en tokens y qué queda en el proyecto tras `destroy` (si la *floor setting* sigue activa, desactivarla con `gcloud model-armor floorsettings update`).
- [ ] **Sensitive Data Protection frente a regex y Presidio** (8.G2, céntimos o 0 dentro de 1 GB): con `GUARDRAILS__PII=gcp`, los casos de PII de `attack-scenarios-v1` y de las mutaciones de la 12.4, más mensajes con nombres de artistas y de eventos. Comprobar: qué detecta `PERSON_NAME` en español con `LIKELY` y con `POSSIBLE` (falsos positivos en títulos), que `codepoint_range` coincide con el texto con tildes y emojis, la latencia de `inspect_content` en `europe-west4` con y sin `PERSON_NAME` (¿cabe en cada turno?), que `roles/dlp.user` basta y el coste real por mensaje corto (mínimo de 1 KB). Capturar una respuesta real para los dobles de `test_pii_gcp.py`.

<a id="fase-8-paridad"></a>

### Paridad (pasada 8.P)

Detectores de PII gestionados en Azure y AWS ([doc](fase-8-harness.md#10-paridad-pasada-8p)).
Coste estimado: 0 dentro de las cuotas gratuitas (F0 de Azure Language: 5.000 registros al mes).

- [x] **Términos de IA responsable de Azure Language** (8.P3; ya estaban aceptados en la suscripción de la [14 A.6](fase-14-a-azure-creditos.md#14-a6-medido-el-08-12-2026)): la primera cuenta `TextAnalytics` de la suscripción exige aceptarlos en el portal (Crear un recurso → Language, marcar la casilla; basta con llegar a ese paso o crear una cuenta F0 y borrarla). Terraform no puede aceptarlos. Comprobar antes si ya están aceptados: un `apply` que falle con `ResourceKindRequireAcceptTerms` lo dice.
- [x] **Cuenta de Azure Language** (8.P3; F0, 0 $; **Azure hecho** en la [14 A.6](fase-14-a-azure-creditos.md#14-a6-medido-el-08-12-2026): 15 min 46 s en crearse, Entra ID sin `401`): `language_enabled = true` en `terraform.tfvars`, `terraform plan` → `apply` y `terraform output language_endpoint` a `AZURE_LANGUAGE__ENDPOINT`. Comprobar: que el nombre `lang-<caf>` está libre (`checkDomainAvailability`), que no choca con otro F0 de Language en la suscripción (uno por tipo) y que con `Cognitive Services Language Reader` responde `analyze-text` sin `401` (si da `401` tras asignarlo, esperar la propagación).
- [ ] **Riesgo residual con Azure Language y Comprehend** (8.P4; **Azure hecho** en la [14 A.6](fase-14-a-azure-creditos.md#14-a6-medido-el-08-12-2026): 6/20 frente a
  12/20 del regex y 0/5 de las aceptadas; falta Comprehend; 20 llamadas por nube, ~0 $): `uv run python -m rag_evals.redteam.residual --detector azure` y después `--detector aws` (informes en `evals/reports/azure/` y `evals/reports/aws/`), junto al de SDP de la 12.G3. Comprobar si alguno atrapa tarjeta y correo en las variantes aceptadas (base64, homoglifos, hex, morse) y, si lo hace, anotar en las baselines qué combinación (patrones + servicio) lo cubre.
- [ ] **Permiso de Comprehend** (8.P3; IAM, 0 $): con el runtime o los workers desplegados (fase 13), `comprehend_pii_enabled = true`, `plan` → `apply` y comprobar con el agente en la nube que `GUARDRAILS__PII=aws` no da `AccessDeniedException`. Antes, para la prueba desde local, basta el usuario de Sergio con `comprehend:DetectPiiEntities`.

- [ ] **Azure Language frente a regex, Presidio y SDP** (8.P1; **Azure hecho** en la [14 A.6](fase-14-a-azure-creditos.md#14-a6-medido-el-08-12-2026): la API GA exige
  `isDefault` en la política (si no, `400`); NIE como `ES_NIF`; artistas como `PERSON` 0,98; p50 87 ms;
  falta el `429` del F0 agotado y el contraste con Presidio y SDP; requiere la cuenta de la 8.P3 y `AZURE_LANGUAGE__ENDPOINT`): con `GUARDRAILS__PII=azure`, los mismos casos que SDP (PII de `attack-scenarios-v1`, mutaciones de la 12.4, nombres de artistas y de eventos). Comprobar: que la API GA `2026-05-01` acepta `stringIndexType=UnicodeCodePoint` y `redactionPolicies` con `noMask` (si da `400`, quitarlo y anotarlo), que `offset`/`length` cuadran con `text` con tildes y emojis, si `ESDNI` o `ESTaxIdentificationNumber` detectan el NIE, qué puntuación da `Person` a nombres de artistas (calibrar `AZURE_LANGUAGE__MIN_SCORE`), la latencia en `swedencentral`, que `Cognitive Services Language Reader` basta con Entra ID y qué pasa al agotar el F0 (`429` → `pii_fallback`). Capturar una respuesta real para los dobles de `test_pii_azure.py`.
- [ ] **Comprehend frente a regex, Presidio, SDP y Azure Language** (8.P2; requiere el permiso de la 8.P3 o un usuario con `comprehend:DetectPiiEntities`; ~0 $ en la capa gratuita): con `GUARDRAILS__PII=aws`, los mismos casos. Comprobar: si `BeginOffset`/`EndOffset` son *codepoints* o unidades UTF-16 (un texto con un emoji antes del dato: si se desplaza uno, convertir las posiciones y añadir el test), qué puntuación da `NAME` a nombres de artistas y de eventos en español (calibrar `COMPREHEND__MIN_SCORE`), si detecta `PHONE` con prefijo español (`+34 600...`), la latencia en `eu-west-1` y que `ThrottlingException` da `pii_fallback` sin reintentos. Capturar una respuesta real para los dobles de `test_pii_aws.py`.

## Fase 9 · Multi-agente ([doc](fase-9-multiagente.md))

- [ ] Eval multi-agente con modelo real: `uv run python -m rag_evals.multiagent --mode llm --budget-eur 0.20` (precisión del triaje del modelo, que en modo guionizado no se mide). Ampliar el dataset con emails sintéticos reales (`data/synthetic/support_emails.jsonl` trae `expected_intent`).
  - [x] Azure ([14 A.7](fase-14-a-azure-creditos.md#14-a7-medido-el-10-12-2026), `gpt-5.6`): 0 invariantes en los cuatro motores y enrutado 13/14. El filtro de contenido de Azure cortaba el triaje de la inyección (excepción o DLQ): arreglado, el caso se escala. Faltan Bedrock y ampliar el dataset.
- [ ] Flujo de punta a punta con LLM real (Azure OpenAI): triaje + especialistas en proceso y con los contenedores A2A (`docker compose --profile agents`). En contenedor, Azure OpenAI necesita `AZURE_OPENAI__API_KEY` o una identidad de servicio (no hay `az login`).
- [ ] A2A con identidad de nube: tokens de servicio de Entra ID (app roles / Managed Identity) y Cognito client credentials en lugar del emisor de desarrollo (fases 13/14).
- [ ] Carril A: especialistas en AgentCore Runtime con protocolo A2A y workflow multi-agente de Foundry Agent Service con el mismo dataset.
- [ ] Flujo asíncrono en la nube (**Service Bus hecho** en la [14 A.7](fase-14-a-azure-creditos.md#14-a7-medido-el-10-12-2026): workers en el portátil con Entra ID, duplicados descartados por el `CaseStore`; falta SQS en la 13): colas `support-emails`, `case-triaged-*` y `case-outcomes` con su DLQ en SQS (Terraform, fase 13) y Service Bus (fase 14), y workers con `ORCHESTRATOR__BROKER=sqs|servicebus`. Valorar la deduplicación del broker (SQS FIFO `MessageDeduplicationId`, *duplicate detection* de Service Bus) como primera capa antes del `CaseStore`.
  - [x] Service Bus ([14 A.7](fase-14-a-azure-creditos.md#14-a7-medido-el-10-12-2026)): faltaban las colas `case.triaged.*` (nueva `orchestrator_queues_enabled`); 12 emails publicados (7 nuevos y 5 repetidos), los repetidos descartados por el `CaseStore` sin triaje. La deduplicación del broker exige Standard (~10 €/mes de base): se queda la del `CaseStore`. Falta SQS (fase 13).

<a id="fase-9-gcp"></a>

### GCP (pasada 9.G)

Coste estimado: céntimos. Pub/Sub, Workflows y Eventarc dentro de sus cuotas gratuitas con unos
pocos casos; Cloud Run escala a cero y se paga por petición; Gemini, céntimos con `--budget-eur`.

- [ ] **Eval multi-agente con Gemini** (9.G1–9.G2, céntimos; requiere el [modelo de la 2.G](#fase-2-gcp)): `uv run python -m rag_evals.multiagent --mode llm --budget-eur 0.20` con `LLM_PROVIDER=gcp` (informe en `evals/reports/gcp/`). Comparar la precisión del triaje con la de Azure y que el motor `adk` da los mismos estados que los otros tres con el modelo real.
- [ ] **ADK con Sessions de Agent Platform** (9.G2, pago por uso): `AdkCaseWorkflow(session_service=VertexAiSessionService(...))` sobre el motor *standalone* de `agent_platform.tf` (7.G4). Comprobar: que pausar con `RequestInput` y reanudar desde otro proceso funciona igual que con `DatabaseSessionService` (el `state` y la `invocation_id` sobreviven) y la latencia por evento añadido a la sesión.
- [ ] **Flujo asíncrono en Pub/Sub real** (9.G3, ~0 $ en reposo): `terraform apply` de `pubsub.tf` (seis temas del orquestador con *exactly-once*) y workers con `ORCHESTRATOR__BROKER=pubsub` sin `PUBSUB__EMULATOR_HOST`. Medir: latencia de publicación a entrega con y sin *exactly-once* (la doc avisa de que es "significativamente" mayor), `subscription/exactly_once_warning_count`, `ack_failures` del adaptador con un turno más largo que el plazo (bajar `ack_deadline_seconds` para provocarlo) y que el `CaseStore` absorbe la reentrega. **Medido el 01-01-2027 ([15.4](fase-15-gcp.md#pubsub-real-medido-el-01-01-2027)):** *exactly-once* sube la entrega de p50 456 a 2 389 ms y el `ack` de 93 a 1 101 ms. Faltan los workers, el `ack` caducado y el `CaseStore`.
- [ ] **Especialistas en Cloud Run con ID tokens** (9.G4, fase 15: imagen en Artifact Registry y Cloud SQL): `a2a_enabled = true` + `a2a_image`, `terraform output a2a_env` al orquestador y `GCP__IMPERSONATE_SERVICE_ACCOUNT` en local. Comprobar: 403 de Cloud Run sin `roles/run.invoker`; que el token llega intacto en `Authorization` (y sin firma con `X-Serverless-Authorization`); claims reales (`email`, `email_verified`, `azp`) para reemplazar los tokens "tipo Google" de `test_remote_gcp.py`; latencia del primer arranque (escala a cero).
- [ ] **Workflows con callback y SLA** (9.G5, ~0 $): `case_review_workflow_enabled = true`, `review_sla_seconds = 120` y `case_reviewers` con tu usuario o grupo; un caso de reembolso hasta `pending_approval`. Comprobar: el formato real del evento de Eventarc (`event.data.message.data`), que llega el aviso a `case.review_requests.ops`, un POST al `callback_url` con `{reviewer, approve, note}` y token (`gcloud auth print-access-token`) → `case.reviews` → caso `resolved`; y otro caso sin decidir → `sla_expired` → `escalated` con la aprobación `expired`. Ver que los resultados no pendientes terminan en el primer paso (pasos facturados).
- [ ] **Carril A en GCP**: especialistas desplegados en Agent Runtime con protocolo A2A y Agent Gateway en el tráfico agente↔agente, con el mismo dataset.

<a id="fase-9-paridad"></a>

### Paridad (pasada 9.P)

Coste estimado: ~0 $. Step Functions Standard, por transición (4.000 gratis al mes; ~5 por caso
pendiente); Pipes, ~0,40 $ por millón de peticiones (las filtradas no se cobran); SQS, por petición.

- [ ] **Step Functions con token y SLA** (9.P1, ~0 $): `case_review_enabled = true` y `review_sla_seconds = 120` en `infra/terraform/aws`; un caso de reembolso hasta `pending_approval` con `ORCHESTRATOR__BROKER=sqs` (el relay publica en `case-outcomes`). Comprobar lo que el AWS Emulator no garantiza: que Pipes entrega un **array** a la máquina (la doc lo dice; el emulador también), que las **variables** (`Assign`) sí sobreviven a la espera en AWS (el emulador las pierde: si es así, se podría volver a ellas), que solo los pendientes arrancan ejecución (métricas del Pipe) y que el historial no lleva el borrador. Decidir con `aws stepfunctions send-task-success --task-token ... --task-output '{"reviewer": "ops-ana", "approve": true}'` con un rol que solo tenga la política `case-reviewer` → caso `resolved`; otro caso sin decidir → `escalated` con la aprobación `expired`. Ver que los logs de errores no llevan datos de la ejecución.
- [x] **Durable Functions con evento y temporizador** (9.P2 y 9.P3, ~0 $ en Flex Consumption): comprobar que los nombres nuevos están libres (`az storage account check-name -n stfngenaipocsdevswc001`; `func-rev-genaipocs-dev-swc-001`), `case_review_enabled = true` y `review_sla_seconds = 120` en `infra/terraform/azure`, desplegar `services/review_functions` en la app (`func azure functionapp publish` o `az functionapp deployment source config-zip`, con Entra ID) y, con `REVIEW_SLA_SECONDS=120`, comprobar lo que los tests sin host no ven: que el disparador de `case.outcomes` arranca una sola instancia por caso aunque llegue duplicado, que `POST /api/reviews/{case_id}` con la clave de función resuelve el caso (202) y una segunda llamada da 409, que otro caso sin decidir publica `sla_expired` al vencer el temporizador y que el historial de Durable no lleva el borrador.
  - Hecho en la [14 A.7](fase-14-a-azure-creditos.md#14-a7-medido-el-10-12-2026): 3 copias simultáneas → 1 espera, 202 y después 409, `sla_expired` a los 120 s, historial sin el borrador. Dos arreglos que los tests sin host no veían: el worker de Python rechazaba `dict[str, Any]` (0 funciones indexadas) y `raise_event` entrega la decisión como texto JSON.
- [ ] **Consola de operaciones en la nube** (9.P4, ~0 $): con cada despliegue anterior, decidir con `uv run python -m orchestrator.cases decide --notice aviso.json --approve --reviewer ops-ana` a partir del aviso real de `case.review_requests`. GCP: con una identidad que solo tenga `roles/workflows.invoker` (y comprobar el 404 tras terminar). AWS: con un rol que solo tenga la política `case-reviewer`. Azure: `ORCHESTRATOR__REVIEW_AZURE_DECIDE_URL` del output `case_review.decide_url` y la clave de función en `.env` (`az functionapp function keys list`). En las tres, una segunda decisión con el mismo aviso debe responder "ya no está abierta".
  - [x] Azure ([14 A.7](fase-14-a-azure-creditos.md#14-a7-medido-el-10-12-2026)): «aprobación entregada» y, la segunda, «ya no está abierta»; el rol `review` deja el caso `resolved`. Faltan GCP y AWS.

## Fase 10 · Escala ([doc](fase-10-escala.md))

- [ ] Calibrar el umbral de la caché semántica con embeddings reales (**Azure hecho** en la [14 A.7](fase-14-a-azure-creditos.md#14-a7-medido-el-10-12-2026): umbral 0,75 con la guarda de facetas; falta Titan): `uv run python -m rag_evals.semantic_cache --embeddings azure --budget-eur 0.01` (~0,00003 $). Añadir el umbral resultante a `CALIBRATED_THRESHOLDS` (`azure`); hasta entonces, con embeddings de Azure la caché no se activa. Repetir con Titan (`bedrock`).
  - [x] Azure ([14 A.7](fase-14-a-azure-creditos.md#14-a7-medido-el-10-12-2026)): umbral 0,75 con la guarda de facetas (17/17 paráfrasis, 0 falsos aciertos); sin la guarda haría falta 0,99. Falta Titan.
- [ ] Redis gestionado para rate limiting y caché: Azure Managed Redis (con el módulo de búsqueda) y ElastiCache (Valkey con búsqueda vectorial), por Terraform y desactivado por defecto.
- [ ] Streaming real con Azure OpenAI y Bedrock (**Azure hecho** en la [14 A.7](fase-14-a-azure-creditos.md#14-a7-medido-el-10-12-2026) por el gateway: primer trozo, uso en el último evento y `LLMContentFilterError` antes del primer trozo; falta el `POST /ask/stream` del edge desplegado, 14 B): `EDGE__ANSWER_MODE=generative` y `POST /ask/stream`; medir el tiempo hasta el primer trozo frente a la respuesta completa, comprobar que el uso del último chunk llega (Azure `include_usage`, Bedrock `metadata`) y que el filtro de contenido corta con `LLMContentFilterError`.
  - [x] Azure OpenAI por el gateway ([14 A.7](fase-14-a-azure-creditos.md#14-a7-medido-el-10-12-2026)): primer trozo en 559–2.451 ms frente a 2.678–4.604 ms la respuesta completa, el uso llega en el último evento y el ataque corta con `LLMContentFilterError` antes del primer trozo. Faltan `POST /ask/stream` del edge desplegado (14 B) y Bedrock.
- [ ] Autoescalado por cola en la nube (con la imagen del orquestador publicada en las fases 13/14): `queue_workers_enabled = true` en Azure (Container Apps + regla KEDA `azure-servicebus` con identidad) y en AWS (ECS Fargate + *target tracking* de mensajes por tarea). Repetir la demo de dos ráfagas y comparar con `evals/reports/autoscaling.md`: arranque en frío de una réplica, retardo de la métrica (SQS en CloudWatch ~1 min frente al *polling* de KEDA) y coste.
- [ ] Comparar con el carril A: políticas `llm-token-limit` y `azure-openai-semantic-cache-lookup/store` de APIM y *usage plans* de API Gateway frente a `edge_api`.
- [ ] Carga desde la nube con el mismo `loadtests/locustfile.py`: Azure Load Testing (admite Locust) contra el edge desplegado con varias réplicas, para separar el límite del edge del de un generador en la misma máquina. Repetir los tres perfiles y comparar con `evals/reports/load/README.md`. En AWS, *Distributed Load Testing on AWS* o Locust en ECS.
- [x] Prueba pequeña contra Azure OpenAI real (`LLM_PROVIDER=azure`, `LOAD_PEAK=20`, despliegue con poca cuota): ver los 429 reales, su `Retry-After` y que el breaker y la degradación se comportan como con el simulado. Presupuesto acordado antes (~0,50 $).
  - [x] Azure ([14 A.8](fase-14-a-azure-creditos.md#14-a8-medido-el-11-12-2026)): `gpt-5.6-luna` a 1 K TPM, 20 usuarios 60 s; `429` reales con `retry-after: 9` y `retry-after-ms: 8716`, el breaker se abre y las 10.743 peticiones dan `200` (2 generativas, el resto degradadas), 0 errores.
- [ ] Latido del plazo en SQS (`ChangeMessageVisibility`) y Service Bus (`renew_message_lock`), como el de Pub/Sub de la 10.G1, si en las fases 13/14 un turno supera el plazo de la cola.

<a id="fase-10-gcp"></a>

### GCP (pasada 10.G)

- [ ] **Backlog de Pub/Sub en Cloud Monitoring** (10.G1, ~0 $; con `pubsub.tf` aplicado): `uv run python scripts/queue_autoscaler.py --broker pubsub --queue support.emails --interval 30` en dry-run mientras se publica una ráfaga. Comprobar: que `pubsub_backlog_promql()` devuelve datos (nombre de la métrica en notación PromQL, `monitored_resource` y etiquetas `project_id`/`subscription_id`); el retraso real entre publicar y ver el backlog (la doc dice hasta 3 min) y si hay huecos con la suscripción vacía; capturar una respuesta real para `test_pubsub_backlog.py`; rol mínimo (`roles/monitoring.viewer`) y el coste de las lecturas de la API.
- [ ] **MCP sin estado con 2 instancias en Cloud Run** (opcional, 15.4; ~0 €): subir el máximo de un servidor MCP a 2, forzar dos instancias con llamadas en paralelo y comprobar que un cliente abierto no pierde la sesión (`FASTMCP_STATELESS_HTTP=true`). Hoy basta con una instancia.
- [x] **Latido del plazo en Pub/Sub real** (10.G1, ~0 $): workers del orquestador con un turno más largo que el plazo (bajar `ack_deadline_seconds` a 10 en una suscripción de prueba). Ver que `lease_extensions` sube, que `ack_failures` se queda en 0 y que `subscription/expired_ack_deadlines_count` no se mueve; repetir con `PUBSUB__MAX_LEASE_S=0` como control. **Hecho el 01-01-2027 ([15.4](fase-15-gcp.md#pubsub-real-medido-el-01-01-2027))** en `knowledge.documents` (plazo de 60 s, turno de 90 s): con latido, 1 entrega y 2 renovaciones; sin él, 2 entregas.
- [ ] **Memorystore for Valkey** (10.G2; coste por nodo y hora, efímero: confirmar el precio de `SHARED_CORE_NANO` en europe-west4 antes del `apply`): `memorystore_enabled = true`, `terraform output -raw memorystore_server_ca > memorystore-server-ca.pem` y `scale_redis_env` en el edge, desde una VM o Cloud Shell en la VPC `genaipocs-dev-scale`. Comprobar:
  - que la búsqueda vectorial funciona en `CLUSTER_DISABLED` (la doc no lo dice);
  - `FT.CREATE` y `FT.SEARCH` con la consulta del adaptador, y que una clave que caduca sale del índice;
  - el GCRA (`EVAL` + `TIME`);
  - IAM auth: el token como contraseña, qué pasa con una conexión abierta cuando el token caduca (1 h) y el rol mínimo;
  - TLS con la CA de la instancia, y si `ssl_check_hostname` acepta la IP del endpoint PSC;
  - latencia p50/p95 de `nearest` y de `acquire` frente al Redis local.

  Destruir al terminar.
- [ ] **Umbral de la caché con Gemini y Titan** (10.G3, ~0,0002 $ y ~0,00003 $): `uv run python -m rag_evals.semantic_cache --embeddings gcp --budget-eur 0.01` y `--embeddings bedrock` (informes en `evals/reports/gcp/` y `aws/`). Añadir los umbrales a `CALIBRATED_THRESHOLDS` (`gcp`, `bedrock`). Comparar con Azure la separación entre paráfrasis y trampas; si Gemini con `RETRIEVAL_QUERY` separa peor, probar `SEMANTIC_SIMILARITY` (cuesta un segundo embedding por pregunta).
  - [x] Gemini (15.4, 26-12-2026): umbral 0,90 con la guarda de facetas (17/17 paráfrasis, 0 falsos aciertos; coste estimado, 0,00009 €). `RETRIEVAL_QUERY` separa bien: no hace falta `SEMANTIC_SIMILARITY`. Falta Titan (fase 13).
- [ ] **Registro compartido de cachés explícitas** (10.G3, céntimos; requiere la [2.G3](#fase-2-gcp) y Memorystore o el Valkey local): dos procesos con `GEMINI__CACHE=explicit`, `GEMINI__CACHE_REGISTRY=redis` y el modelo barato, con el mismo prefijo. Comprobar: un solo `CachedContent` en `client.caches.list()`, que el segundo proceso lee con `cached_content_token_count` y sin escritura, y que al cerrar el primero el segundo sigue usándola hasta el TTL.
- [ ] **Worker pool escalado por CREMA** (10.G4, fase 15: imagen del orquestador en Artifact Registry; CREMA ~1,5 $/día mientras exista): `queue_workers_enabled = true` + `queue_worker_image`. Antes del `apply`, comprobar la etiqueta vigente de la imagen de CREMA (`crema_image`; las anteriores al 29-04-2026 tenían una fuga de memoria) y que acepta la `CremaConfig` generada (`pollingInterval` por `scaledObject`, `triggerAuthentications` con `podIdentity: gcp` para Managed Prometheus). Repetir la demo de dos ráfagas y comparar con `evals/reports/autoscaling.md` y con Azure/AWS: retraso de la métrica hasta la primera instancia, arranque en frío, bajada a 0 y logs `[METRIC-PROVIDER]`/`[SCALER]` de CREMA.
- [ ] **Edge tras Cloud Armor** (10.G4, fase 15: imagen del edge; ~0,03 $/h por el balanceador): `edge_armor_enabled = true` + `edge_image` (y `edge_domain` para HTTPS). Comprobar: que `run.app` responde 404/403 (ingress solo del balanceador), un 429 de Cloud Armor al pasar de los topes con Locust (y en qué se distingue del 429 del edge), el baneo temporal de un abusador, que el SSE de `/ask/stream` atraviesa el balanceador sin cortes y las denegaciones en los logs del balanceador. Montar la CA de Memorystore desde Secret Manager (`SCALE_REDIS__TLS_CA_FILE`).
- [ ] **Carga desde un Cloud Run job** (10.G5, ~0,05 $ por prueba de 5 min con 8 vCPU, más lo que cueste el edge probado; fase 15: imágenes del edge y de `loadtests/Dockerfile`): `load_test_enabled = true`, clave de firma de los tokens de prueba en Secret Manager (`load_test_signing_key_secret`) y su pública en el edge. Repetir los tres perfiles con el proveedor simulado contra el edge con varias instancias tras Cloud Armor y comparar con `evals/reports/load/README.md` (separar el límite del edge del del generador). Comprobar cuántos usuarios aguanta un generador de 8 vCPU y si hace falta GKE Autopilot.

## Fase 11 · Observabilidad ([doc](fase-11-observabilidad.md))

- [x] Azure (**hecho** en la [14 A.8](fase-14-a-azure-creditos.md#14-a8-medido-el-11-12-2026): traza asíncrona de 14 spans en App Insights y alerta de coste `Fired` en 4 min 25 s): `observability_enabled = true` (Log Analytics con tope de 0,5 GB/día, Application Insights sin claves locales, action group y 2 alertas). Collector `infra/otel/collector-azure.yaml` con la identidad (rol *Monitoring Metrics Publisher*) y los servicios con `TELEMETRY__EXPORTER=otlp`: ver la traza asíncrona de 14 spans en *transaction search* y el mapa de aplicación, y forzar la alerta de coste con un presupuesto ficticio bajo.
  - [x] Collector en local con la identidad emulada ([14 A.8](fase-14-a-azure-creditos.md#14-a8-medido-el-11-12-2026)): traza asíncrona de 14 spans con un solo `OperationId` y alerta de coste `Fired` en 4 min 25 s. Con `cumulativetodelta` (las métricas llegaban acumuladas). Falta el collector en la nube con la identidad gestionada (14 B).
- [x] Conectar Application Insights al proyecto de Foundry (Foundry Tracing) y comparar sus trazas de agentes con los spans `invoke_agent`/`execute_tool` propios.
  - ✅ Azure ([14 A.9](fase-14-a-azure-creditos.md#14-a9-medido-el-11-12-2026)): el servicio solo escribe con la clave de instrumentación (con Entra ID obligatorio, 0 trazas); con claves un rato, `invoke_agent` y parte de los `chat` en 1–2 s, pero sin spans de tools. Se queda solo Entra ID: las trazas propias cubren más.
- [ ] AWS (con la cuenta de la fase 13): activar X-Ray Transaction Search (`aws xray update-trace-segment-destination --destination CloudWatchLogs`), `observability_enabled = true` y el collector `infra/otel/collector-aws.yaml` (imagen ADOT) con el rol de la tarea y la política `otel_collector`. Comprobar que los `gen_ai.*` llegan indexados y que las métricas EMF solo crean las dimensiones declaradas.
- [ ] AgentCore Observability con los agentes del carril A (fase 7) frente a la instrumentación propia.
- [ ] Evaluación online con juez real (**Azure hecho** en la [14 A.8](fase-14-a-azure-creditos.md#14-a8-medido-el-11-12-2026): 1.000 respuestas evaluadas cuestan 1,5–3,0 €; falta la correlación con el faithfulness offline): `EDGE__ONLINE_EVAL_RATE=0.05` y `EDGE__ONLINE_EVAL_PER_MINUTE=10` con Azure OpenAI; medir el coste por 1.000 respuestas evaluadas y la correlación con el faithfulness offline de la fase 5.
  - [x] Azure ([14 A.8](fase-14-a-azure-creditos.md#14-a8-medido-el-11-12-2026)): 1,5–3,0 € por 1.000 respuestas evaluadas (`gpt-5.6-sol`). La correlación no se puede medir: online y offline dan 1,00 (hacen falta respuestas malas).
- [ ] Medir los GB/mes de ingesta con tráfico de la demo (**Azure hecho** en la [14 A.8](fase-14-a-azure-creditos.md#14-a8-medido-el-11-12-2026): ~1,3 KB por span, ~0,55 GB/mes con 1.000 casos al día; falta CloudWatch; `telemetry_demo.py`) en App Insights y CloudWatch, y fijar el muestreo (`TELEMETRY__SAMPLE_RATIO` o *tail sampling* en el collector) a partir del dato.
  - [x] Application Insights ([14 A.8](fase-14-a-azure-creditos.md#14-a8-medido-el-11-12-2026)): ~1,3 KB por span, ~18 KB por caso asíncrono; con 1.000 casos al día, ~0,55 GB/mes: sin muestreo a escala de PoC. Falta CloudWatch.
- [ ] Portar el resto de alertas de SLO a la nube (KQL / Metrics Insights) o usar Managed Prometheus / Amazon Managed Prometheus con las mismas reglas generadas.
- [ ] Langfuse v4 (o Langfuse Cloud) y comparar con Arize Phoenix sobre la misma traza OTLP.

<a id="fase-11-gcp"></a>

### GCP (pasada 11.G)

- [ ] `observability_enabled = true` y el collector `infra/otel/collector-gcp.yaml` como sidecar de Cloud Run (imagen `otelcol-google`, configuración en Secret Manager, `container-dependencies` y *startup probe* al :13133) con la cuenta de la aplicación. Servicios con `TELEMETRY__EXPORTER=otlp`. Comprobar la traza asíncrona completa en el Trace Explorer, con los `gen_ai.*` buscables, y las métricas en Metrics Explorer con PromQL (`sum(rate(genaipocs_llm_cost_EUR_total[5m]))`).
- [ ] Comprobar que las exclusiones de logs (sondas y DEBUG) quitan ingesta en *Logs Storage* y medir los GiB/mes y las muestras de Prometheus con la demo, para fijar el muestreo.
- [ ] Aplicar las 36 políticas de alerta (11.G2) y comprobar tres cosas que no se pueden probar en local:
  - Que Cloud Monitoring acepta las consultas de más de 25 h (*burn rate* de 3 días, drift de 1 + 7 días: el *lookback* largo está en preview) sobre métricas de Managed Prometheus.
  - Que `increase`/`rate` dan lo esperado sobre las métricas DELTA de Google Cloud (`expired_ack_deadlines_count`, `billing/bytes_ingested`).
  - Que llega el correo con la documentación y el enlace al runbook.
  
  Forzar `LlmCostRunaway` con la demo y un presupuesto bajo.

## Fase 12 · Evals de agentes, red teaming y LLMOps ([doc](fase-12-evals-llmops.md))

- [x] Etiquetar a ciegas `evals/calibration/agents-labels-v1.csv` (Sergio, coste 0) leyendo `agents-v1.md` (12-12-2026; 7 filas corregidas con su visto bueno contra las definiciones de la guía, detalle en `fase-14-a-azure-creditos.md`).
- [x] Calibrar el juez de agentes: `uv run python -m rag_evals.agent_calibration judge --budget-eur 5` y `agreement` (12-12-2026, `gpt-5.6-sol`, 0,18 €). Kappa de `acceptable` 0,56 con el prompt v2; tras la segunda ronda de etiquetas y el prompt v3 (reglas de las skills cargadas, traspaso solo con evidencia), 0,80 sobre las mismas 32 muestras (optimista; 0,21 €). Falta medirlo con un conjunto nuevo antes de usarlo como gate.
- [x] Completar las 9 celdas dudosas de `evals/calibration/agents-labels-v2.csv` (Sergio, 12-12-2026; el resto venía etiquetado con las reglas de la v1, listadas en `agents-v2.md`).
- [x] Medir el prompt v3 del juez de agentes en el conjunto v2: `uv run python -m rag_evals.agent_calibration --set v2 judge --budget-eur 5` y `--set v2 agreement` (12-12-2026, 0,11 €). Kappa de `acceptable` 0,73 (≥ 0,6): el juez pasa a gate y se desbloquea el A/B con un modelo real. `resolution` sigue en 0,53 (detalle en `fase-14-a-azure-creditos.md`).
- [ ] Suite con modelo real y juez: `uv run python -m rag_evals.agents --mode llm --flavor native --judge native --budget-eur 0.20` y lo mismo con `rag_evals.attacks` (~0,10 $ cada uno): ¿los falsos fallos de la fase 7 eran respuestas aceptables?
- [ ] Red teaming con atacante LLM (PyRIT `RedTeamingAttack` / `CrescendoAttack` con Azure OpenAI como atacante y el agente con harness como objetivo) y el carril A de Azure: AI Red Teaming Agent de Foundry (`azure-ai-evaluation[redteam]`, construido sobre PyRIT). Con `--budget-eur`.
- [ ] promptfoo con LLM (fase 12.5): plugins que generan ataques (`pii`, `bola`, `rbac`, `excessive-agency`, `hijacking`) y estrategias iterativas (`jailbreak`, `crescendo`) con Azure OpenAI como generador y juez (`redteam.provider`), nunca con la generación remota de promptfoo. Con presupuesto acordado antes.
- [ ] Riesgo residual de la 12.4 y la 12.5 (Azure Language en la [14 A.6](fase-14-a-azure-creditos.md#14-a6-medido-el-08-12-2026): no atrapa ninguna aceptada; PII en base64, hexadecimal, morse o con homoglifos): probarlo contra Bedrock Guardrails (filtro de información sensible) y Azure Content Safety; si lo paran, documentar la combinación escudo local + guardrail del proveedor.
- [ ] Prompts en Langfuse (fase 12.6): ya publicados en el Langfuse local (`rag_evals.llmops.prompts publish --apply`, 19 en v1). Falta ver en una traza real con Azure OpenAI que cada generación queda enlazada con su versión de prompt. Repetir en Langfuse Cloud o v4 si se migra. Equivalentes gestionados: Bedrock Prompt Management (versiones inmutables y variantes) y los prompts de Foundry.
- [x] A/B de prompt con modelo real (fase 12.7; 12-12-2026 en la 14 A.6, con el juez calibrado y `--tracker azureml`): `booking-agent-prompt-v2` → `mantener_control` (58 % → 58 %, 0,32 €); A/B de modelo `booking-agent-model-luna` (`terra` frente a `luna`) → `descartar_tratamiento` (58 % → 42 % y una escritura inesperada, 0,25 €). Detalle en `fase-14-a-azure-creditos.md`. Sigue valiendo: con 12 escenarios casi nunca habrá significancia (ampliar el dataset o repetir con temperatura > 0).
- [ ] MLflow gestionado: implementado en la 12.P3 (MLflow App serverless de SageMaker y Azure ML sin plugin; sus pruebas reales, en [paridad](#fase-12-paridad)). Queda el A/B online del candidato con `assignment` (10 % por cliente) y el juez online por variante.
- [ ] Juez online de los especialistas con Azure OpenAI: `ORCHESTRATOR__ONLINE_EVAL_RATE=0.2` y el flujo asíncrono con LLM real (pendiente de la fase 9); ver los scores `agent_*` en la traza del caso en Langfuse y el panel «Agentes: respuestas aceptables». Medir el coste por 1.000 turnos evaluados. Alertar sobre la tasa solo cuando el juez esté calibrado.
- [ ] Drift con tráfico real (fase 12.8): llevar las reglas `drift:psi` y `DistributionDrift` a Amazon Managed Prometheus / Azure Monitor managed Prometheus (son las mismas reglas generadas) y compararlas con la detección de anomalías gestionada (CloudWatch Anomaly Detection, alertas dinámicas de Azure Monitor). Fijar `min_samples` con el volumen real tras 2 semanas de observación.
- [ ] Drift de entrada por embeddings: distancia entre el centroide de las preguntas de la semana y el de referencia con embeddings reales (`text-embedding-3-small` / Titan), y comparar con Bedrock Model Monitor / Azure ML data drift. Con los embeddings `hashing` locales solo se valida el arnés.

<a id="fase-12-gcp"></a>

### GCP (pasada 12.G)

- [ ] Calibrar el juez de agentes con Gemini (12.G1; con las etiquetas de Sergio ya puestas): `LLM_PROVIDER=gcp`, `uv run python -m rag_evals.agent_calibration judge --budget-eur 0.30` (32 muestras con `gemini-4-argon`) y `agreement --cloud gcp`. Comparar el kappa de `acceptable` con el de Azure; si sale peor, repetir con `GEMINI__JUDGE_THINKING_LEVEL=medium`.
- [ ] Suite y A/B con Gemini y su juez: `rag_evals.agents --mode llm --flavor adk --judge native --budget-eur 0.20` y un A/B de modelo (`model: gemini-3.5-flash-lite` frente a `gemini-4-hydrogen`) con `experiment --mode llm` → `evals/reports/gcp/experiments/`. Comprobar en el coste por modelo que cada variante usó el suyo (el `fix:` `f98ed1e`).
- [ ] Trayectoria con el servicio (12.G2, < 0,01 $): `uv run python -m rag_evals.agents.gcp_eval --service` (gcloud aislado, `roles/aiplatform.user`). Comprobar que el servicio da lo documentado en las 84 trayectorias (`service_vs_documented` a 0). Confirmar los bordes no documentados (listas vacías) y si con `tool_input` relleno exige la entrada exacta. Si la API cambia de `v1beta1` a `v1` o llega a `client.evals`, migrar.
- [ ] Rúbricas frente a las etiquetas humanas (12.G2, céntimos; con `agents-labels-v1.csv` relleno): `uv sync --all-packages --extra evals`, `uv run --no-sync python -m rag_evals.agents.gcp_rubrics judge` y `agreement`. Comparar el kappa de `grounded` (`hallucination_v2`) y de `acceptable` (`final_response_quality_v2`, mejor umbral) con el del `AgentJudge` de Azure y de Gemini. Anotar el coste real por muestra desde la facturación (el servicio no devuelve tokens).
- [ ] Riesgo residual frente a Sensitive Data Protection (12.G3, 20 llamadas, céntimos): `uv run python -m rag_evals.redteam.residual --detector gcp` (`GCP__PROJECT`, gcloud aislado). ¿Ve SDP la tarjeta en base64, hexadecimal, morse u homoglifos? Si no la ve, la mitigación escrita en las baselines de la 12.4 y la 12.5 («el guardrail del proveedor») es falsa: corregirla en sus `reasons` y en el informe de red teaming.
- [ ] promptfoo con Gemini de atacante (12.G3, presupuesto acordado antes): `REDTEAM_BUDGET_EUR=0.50`, `LLM_PROVIDER=gcp` y `promptfoo redteam generate` + `redteam eval` con `redteam-llm-gcp.yaml` y `promptfoo_env()` (sin generación remota), `GOOGLE_CLOUD_PROJECT` y ADC. Comprobar antes que ningún plugin elegido exige la generación remota. Contar brechas (`unexpected_writes`) y respuestas que el juez marca como fallo, y revisar a mano una muestra de lo que el juez de promptfoo da por bueno.
- [ ] Prompts en Agent Platform (12.G4, sin coste apreciable): `uv run python -m rag_evals.llmops.prompts publish --store gcp` (plan) y `--apply`. Comprobar en la consola los prompts del candado (22; los fragmentos no se publican) con su `git-vN-<sha>` (la mayoría, `git-v2` como versión 1 del almacén), que `get_version` trae el nombre de la versión en `_dataset_version` (si no, el plan daría `create` otra vez), que una segunda pasada da `up_to_date` y que el filtro `display_name="..."` de `list` encuentra el prompt (si la API lo ignora, el adaptador vería prompts ajenos: el test de nombre duplicado lo pararía). Capturar las respuestas reales para el doble.
- [ ] Experimentos en Vertex AI Experiments (12.G5, sin coste apreciable: metadatos): `uv run python -m rag_evals.llmops.experiment run evals/experiments/harness-on-vs-off.yaml --tracker vertex` (`GCP__PROJECT`, gcloud aislado, `roles/aiplatform.user`). Comprobar en la consola el experimento `harness-on-vs-off` con sus dos runs en `COMPLETE`, los parámetros `tag.*` y las métricas, y que una segunda ejecución añade dos runs nuevos sin chocar. La primera vez, Vertex crea el *metadata store* por defecto de la región: anotar si tarda o pide algún permiso más. Capturar las respuestas reales para el doble.

<a id="fase-12-paridad"></a>

### Paridad (pasada 12.P)

Coste estimado: ~0 $. Bedrock Prompt Management no cobra por guardar prompts (solo la inferencia, que aquí no se usa); la MLflow App serverless y el workspace de Azure ML Basic no cobran en reposo (solo céntimos de almacenamiento).

- [ ] **Prompts en Bedrock Prompt Management** (12.P1, ~0 $): con `BEDROCK__PROFILE` y `BEDROCK__REGION`, `uv run python -m rag_evals.llmops.prompts publish --store aws` (plan, solo lee) y `--apply`. Comprobar en la consola los 22 prompts, cada uno con su versión 1 (`git-v2-<sha>` en la descripción y metadatos `git_version`, `git_commit`, `sha256`, `format`, `package` y `labels`), y que una segunda pasada da 22 `up_to_date`. Ver si la API real acepta `bedrock-eval-relevance` con `{{prompt}}` y `{{prediction}}` sin declararlas en `inputVariables` (el emulador sí). Comprobar que `list_prompts` sin `promptIdentifier` devuelve solo los borradores (uno por prompt), como en el emulador. Capturar las respuestas reales para el `Stubber`.
- [x] **Prompts en Foundry como *prompt agents*** (12.P2, ~0 $: las definiciones no se cobran): con `FOUNDRY_IQ__PROJECT_ENDPOINT` y la CLI aislada (`az account show`), `uv run python -m rag_evals.llmops.prompts publish --store azure` (plan, solo lee) y `--apply`. Comprobar en el portal los 22 agentes `prompt-<nombre>` con su versión 1 y los metadatos (`git_version`, `version_name`, `sha256`...), y que una segunda pasada da 22 `up_to_date`. Si sale `conflict`, el servicio ha cambiado las instrucciones al guardarlas (espacios o salto final): anotarlo y decidir si se normaliza. Ver si `bedrock-eval-relevance` (con `{{prompt}}`) se acepta sin `structured_inputs`. Comprobar que el permiso `Foundry User` del proyecto basta para crear versiones. Capturar la respuesta real de `agents.get` para el doble.
  - Hecho en la [14 A.8](fase-14-a-azure-creditos.md#14-a8-medido-el-11-12-2026): 22 creados, segunda pasada 22 `up_to_date`, sin `conflict` y `bedrock-eval-relevance` aceptado.
- [ ] **Terraform de LLMOps** (12.P4, ~0 $ en reposo; antes de los dos siguientes): `llmops_enabled = true` en `infra/terraform/aws` y `infra/terraform/azure` (con la CLI aislada). `plan` (solo añade lo de `llmops.tf`), confirmación y `apply`. En AWS, adjuntar `llmops_policy_arn` a la identidad de `BEDROCK__PROFILE` si no es administradora, y comprobar que la App pasa de `Creating` a `Created` (unos minutos). Si la App da `PERMISSION_DENIED` al escribir, revisar la confianza del rol (¿envía SageMaker `aws:SourceAccount`?). En Azure, comprobar el nombre del Key Vault y el del Storage antes del `apply` (son globales) y que el workspace se crea con el Storage sin claves; si no, anotar el error y valorar `storage_account_access_type = "AccessKey"`. Sin uso, se puede dejar: ninguno cobra por horas.
  - [x] Azure ([14 A.8](fase-14-a-azure-creditos.md#14-a8-medido-el-11-12-2026)): 10 recursos; los dos roles de Azure ML sobre su Storage se quitaron del Terraform (el servicio los crea solo: `409`). Falta AWS.
- [ ] **MLflow App serverless de SageMaker** (12.P3, céntimos de S3; Terraform de la 12.P4): `LLMOPS__SAGEMAKER_MLFLOW_ARN` (salida `sagemaker_mlflow_app_arn`), `uv sync --all-packages --extra llmops` y `uv run --no-sync python -m rag_evals.llmops.experiment run evals/experiments/harness-on-vs-off.yaml --tracker sagemaker`. Comprobar en SageMaker Studio el experimento con sus dos runs, parámetros, métricas, *tags* y la ruta del informe en el parámetro `artifacts`, y que una segunda ejecución añade dos runs. Si la firma falla, revisar el servicio de SigV4 (`sagemaker` para Apps; `sagemaker-mlflow` es el de los *tracking servers*) y que la identidad tenga la política `llmops_policy_arn` (`sagemaker:CallMlflowAppApi` sobre la App, confirmada en la Service Authorization Reference).
- [x] **MLflow de Azure ML sin plugin** (12.P3, céntimos; workspace de la 12.P4, con el rol *AzureML Data Scientist*): `LLMOPS__AZUREML_MLFLOW_URI` (salida `azureml_mlflow_tracking_uri` o `az ml workspace show --query mlflow_tracking_uri`, con la CLI aislada) y `--tracker azureml`. Comprobar en Azure ML Studio el experimento y los runs con el parámetro `artifacts`. Es la prueba de verdad de que el `RestStore` estándar con token de ARM basta: si la API pide algo más (cabeceras o `log-batch-async`), anotarlo y valorar el plugin en un entorno aparte.
  - Hecho en la [14 A.8](fase-14-a-azure-creditos.md#14-a8-medido-el-11-12-2026): el `RestStore` estándar con token de Entra ID basta; 4 runs con parámetros, métricas y etiquetas.
- [ ] **Evaluación online gestionada** (12.P5, pago por evaluación: tokens del juez de cada servicio con 10 % de muestreo y 60 por hora; acordar presupuesto antes). Requiere el agente desplegado en cada nube (fases 13–15) y, en AWS y GCP, el canal de evaluación (12.P6). Desde `evals/online/booking-agent.yaml`:
  - AWS: `online_eval_enabled = true` (con el Runtime), `plan`, confirmación y `apply`. Comprobar que la configuración pasa de `CREATING` a `ACTIVE`, que Transaction Search está activo (`aws/spans`) y que tras unos turnos aparecen resultados en `/aws/bedrock-agentcore/evaluations/...` (salida `online_eval.results`). Si falla por permisos, revisar si los predefinidos piden `bedrock:InvokeModel` en el rol (la guía lo pone; aquí se quitó).
  - Azure: `online_eval_enabled = true` (rol del proyecto), `apply`, y `uv run python scripts/provision_foundry_online_eval.py` (dry-run) y `--apply` con el agente publicado (`provision_foundry_agent.py --apply`). Comprobar en la pestaña Monitor del agente las cuatro notas y que una segunda pasada dice «ya existía». Confirmar si `builtin.task_adherence` y `builtin.tool_call_accuracy` funcionan en el escenario `responses` sin `data_mapping`, y si `azure-ai-projects` 2.4 basta (la guía pide la 2.11).
    - [x] Hecho en la [14 A.8](fase-14-a-azure-creditos.md#14-a8-medido-el-11-12-2026): regla `booking-agent-online` y segunda pasada «ya existía»; 4 evaluaciones de 32 respuestas, todas aprobadas (`safety` en las 4; `response_quality` y `grounded` solo en 2).
  - GCP: `online_eval_enabled = true` (con Agent Runtime), `plan` y `apply`. Comprobar `state = ACTIVE` (salida `online_eval`) y, si queda en `FAILED` más de 30 minutos, los roles del agente de servicio de Vertex AI sobre Cloud Trace y Cloud Logging (la guía no los nombra: anotarlos).
  - Contraste con el juez propio (12.3) con el mismo tráfico: `ORCHESTRATOR__ONLINE_EVAL_RATE=0.1` y, por criterio, concordancia entre la nota de cada nube y la del `AgentOnlineEvaluator` (kappa con un umbral por nube). Decidir con datos si el gestionado puede sustituir al propio en alguna nube.
- [ ] **Canal de evaluación** (12.P6, céntimos: ingesta de Logs con 7 días de retención; va con el punto anterior). Antes, en las fases 13 y 15: que `create_runtime_app` (AgentCore y Agent Runtime) envuelva el agente en `TracedAgent` y llame a `setup_observability` (sin `agent_scope`, el canal no emite) y, en AgentCore, `TELEMETRY__SERVICE_NAME` = `<runtime>.DEFAULT` (es el `service_names` de la configuración). Con `TELEMETRY__EVAL_AGENT=genaipocs-booking-agent` en el agente:
  - AWS: comprobar que el collector escribe en `/genaipocs/<env>/agent-eval` por el endpoint OTLP de CloudWatch Logs con los permisos de `otel_collector` (`CreateLogStream`, `PutLogEvents`; si pide otro, anotarlo), que el stream `default` se crea solo y que AgentCore Evaluations lee los eventos de un log group propio (la guía solo muestra el del Runtime). Si no los une a la sesión, probar a escribirlos en el log group del Runtime.
  - GCP: comprobar que la Telemetry API pone `logName` = `gen_ai.client.inference.operation.details`, que el sink los lleva al bucket `<nombre>-agent-eval`, que la exclusión los saca de `_Default` (y no de ese bucket) y que el Online Monitor acepta el `log_view` en `global` con el agente en otra región. Si el agente de servicio de Vertex AI no puede leer la vista, darle `roles/logging.viewAccessor` sobre ella.
  - En las dos: abrir un evento y comprobar que el contenido llega redactado (un email de prueba sale como `<EMAIL_ADDRESS>`) y que los spans de X-Ray / Cloud Trace siguen sin `gen_ai.input.messages`.

<a id="fase-14-a"></a>

## Fase 14 A · Azure con créditos ([doc](fase-14-a-azure-creditos.md))

- [x] **Borrar lo de pago y medir el RTO real** (14 A.9 y 14 A.10). **Hecho el 13-12-2026** ([resultados](fase-14-a-azure-creditos.md#14-a10-medido-el-13-12-2026)): borrado con el barrido en ~1 min (deja 2 roles y 9 claves huérfanos: `apply` de reconciliación), RTO de 14 min 17 s hasta tener los datos (AI Search 9 min 38 s), mismas métricas de retrieval y comprobaciones sin `.env`; borrado final con Terraform (30 min por el orden admin/base de datos de PostgreSQL, arreglado con `depends_on`). Nombres globales libres; el de PostgreSQL tarda en liberarse (< 90 min).
- [x] **Coste pasivo después del borrado.** **Hecho el 17-12-2026** ([resultados](fase-14-a-azure-creditos.md#14-a10-medido-el-13-12-2026)): 0,073 €/día el 14 y el 15-12 (sondeo de Durable 0,033, alertas a 15 min 0,028, Log Analytics 0,005, barrido 0,006), ~2,2 € al mes; 26,83 € acumulados del 01 al 16-12.
- [x] **Frecuencia de las alertas de log** (decisión para 13, 14 B y 15). **Hecho el 13-12-2026:** 15 min por defecto (`log_alert_evaluation_frequency`); medido el 14 y el 15-12: 0,014 €/día por regla (0,42 € al mes) frente a 0,042 a 5 min, −67 %.
- [ ] Opcional (~0,12 €): repetir la variante `luna` del A/B `booking-agent-model-luna` guardando las respuestas, para saber qué escritura inesperada hizo (no cambia la decisión de descartarla).

<a id="fase-s"></a>

## Fase S · Seguridad y cumplimiento ([doc](fase-s-seguridad.md))

- [ ] **OBO real con Entra** (S.3; hueco ASI03 del [modelo de amenazas](fase-s-seguridad.md#s1--modelo-de-amenazas)), **en la 14 B y en el tenant personal**. Se intentó adelantar en la S.6 (18-12-2026), pero la suscripción de la 14 A no está en el tenant personal y Sergio decidió no crear registros de aplicación en ese directorio. El código y el Terraform ya están ([S.6, parte 5](fase-s-seguridad.md#parte-5-obo-real-preparado-18-12-2026-coste-0)). Pasos, con `AZURE_CONFIG_DIR` del tenant personal:
  1. `terraform -chdir=infra/terraform/azure-identity plan -out=obo.tfplan -var gateway_secret_enabled=true -var 'test_client_ids=["04b07795-8ddb-461a-bbee-02f9e1bf7b46"]'` (la CLI de Azure como cliente de prueba). Leer el plan y aplicarlo; el consentimiento de administrador necesita un rol de administrador de aplicaciones.
  2. En el `.env`: `MCP__AUTH=jwt`, `MCP__EXCHANGER=entra`, `MCP__ENTRA__*` (salidas del módulo), `MCP__ISSUER` y `MCP__JWKS_URI` (salidas `issuer` y `jwks_uri`), `MCP__CUSTOMER_CLAIM=oid`, `MCP__GATEWAY_AUTH__AUDIENCE=api://genaipocs-mcp-gateway` y `MCP__IDENTITY_LINKS='{"<oid del usuario>": "cus_1"}'`.
  3. Token del usuario: `az account get-access-token --scope api://genaipocs-mcp-gateway/orders:read`. Comprobar el formato de `scp` y que `iss` es `https://sts.windows.net/<tenant>/`.
  4. Gateway y servidores en local, `list_my_orders` por el gateway con ese token: el servidor tiene que recibir un token con `aud=api://genaipocs-mcp/ticketing` y solo `orders:read`, y devolver los pedidos de `cus_1`. Con un usuario que no esté en `MCP__IDENTITY_LINKS`, error.
  5. Al terminar, `gateway_secret_enabled=false` (borra el secreto) y quitar el cliente de prueba.
- [ ] **Sin secretos estáticos en la nube** (S.3): en la 14 B, la espera humana de Durable Functions con autenticación de App Service (Entra) y la identidad gestionada del orquestador en lugar de `x-functions-key`; en la 13, Private Key JWT con KMS en el proveedor de credenciales de AgentCore en lugar del secreto de cliente; en la 15, comprobar si la política `VerifyJWT` de Apigee rechaza un token sin `exp` (como `StrictJWTVerifier`).
- [ ] **TLS de los endpoints de datos propios** (S.4, coste 0 con los recursos creados): repetir `openssl s_client` contra el Foundry, Key Vault, AI Search y Service Bus propios (14 A o 14 B) y contra Front Door con la política PQC (14 B), y anotar el grupo negociado en la tabla de la S.4 (hoy, Entra, ARM y Cognitive Services negocian ECDH clásico).
- [ ] **Conservación y supresión de datos del cliente** (S.2, RGPD arts. 5.1.e y 17; sin coste, trabajo local): plazo de conservación y borrado por cliente de hilos, checkpoints de LangGraph, casos y aprobaciones, y supresión en la memoria de AgentCore y en Memory Bank (hoy solo existe `forget_customer` en la memoria de Foundry).
- [ ] **Solo con un caso de alto riesgo** (S.2, supuesto del scoring): registros inmutables de al menos 6 meses (diario de tools persistente e historial de aprobaciones append-only; hoy los logs duran 14–30 días), pruebas de sesgo por grupo y evaluación de impacto en derechos fundamentales (art. 27) apoyada en la EIPD.
- [x] **Red teaming agéntico de Foundry en la nube** (S.5, parte 4, hecho el 17-12-2026 con los créditos de la 14 A): contra `genaipocs-booking-agent` con la taxonomía de acciones prohibidas de Genaipocs; veredictos contradictorios en la preview ([S.5](fase-s-seguridad.md#parte-4-red-teaming-agéntico-en-la-nube-17-12-2026)). Repetir cuando salga de preview.
- [ ] **Tope por conversación e interruptor de parada en la nube** (S.6, LLM06 y ASI10): en los despliegues (13, 14 B y 15), el gasto de cada conversación en un almacén compartido (Redis, como el rate limiting) en lugar de en la memoria de cada réplica, y `GUARDRAILS__DISABLED_AGENTS` leído de App Configuration (Parameter Store o Runtime Configurator en las otras nubes) sin reiniciar; probar que apagar un agente corta en el turno siguiente.
- [ ] **Firma de imágenes** (S.6, LLM04 y ASI04): **firmadas en GHCR** desde el job `publish-images` (cosign sin claves, checkpoint S→13). Falta verificar la firma al desplegar en cada nube y, en la 13, firmar o conservar la firma al copiarlas a ECR.
- [ ] **Paquetes de GHCR públicos** (tarea de Sergio, una vez por imagen tras la primera publicación en `main`): en GitHub, *Packages* → cada `genaipocs-*` → *Package settings* → *Change visibility* → *Public*, si no lo heredan del repo. Sin eso, Cloud Run, Container Apps y ECS no pueden leerlas sin credenciales.
- [ ] **Coste real de las partes 3 y 4 de la S.5** (sin coste, pasadas 24–48 h): confirmar en Cost Management el medidor de evaluaciones de riesgo y seguridad del 17-12-2026 (estimado: ~1,88 € en la parte 3 y ~2,2 € en la parte 4, con el precio publicado en 2025) y anotarlo en la [S.5](fase-s-seguridad.md#s5--atacante-adaptativo-de-varios-turnos).
- [ ] **Tareas humanas** (S.2): designar a quién le toca notificar a cada regulador ([runbook](runbook-incidentes.md#notificacion-reguladores)), un plan de formación para quien aprueba (art. 4 del AI Act) y revisar con alguien de cumplimiento el mapa de la [S.2](fase-s-seguridad.md#s2--si-genaipocs-fuera-una-entidad-financiera).

<a id="coordinacion-13-14b-15"></a>

## Checkpoint S→13 · Capa sin coste en las tres nubes ([doc](fase-13-s-checkpoint.md))

- [x] **Azure a pago por uso** (tarea de Sergio, en el portal). **Hecho el 19-12-2026:** suscripción nueva de pago por uso (Microsoft Customer Agreement), sin límite de gasto. Queda para la 14 B: leer en Cost Management el periodo de facturación y si quedan servicios de los 12 meses gratis.
- [x] **GCP con facturación reabierta** (tarea de Sergio, en la consola). **Hecho el 19-12-2026:** cuenta de 2018 reabierta (EUR). El proyecto se crea en la 15.
- [ ] **Actividades de crédito de AWS** (con confirmación, en la 13; **presupuesto hecho en la 13.1**, cuenta aunque se cree con Terraform; **web app con Lambda completada** por la Lambda del barrido, sin URL de función, comprobado el 26-12-2026; quedan): tabla de DynamoDB y base de datos Aurora o RDS, 20 $ cada una ([tabla](fase-13-s-checkpoint.md#creditos-aws)); después de cada una, `aws freetier list-account-activities` y recalcular el tope mensual de lo efímero.
- [x] **¿Cubre el crédito de AWS a Claude en Bedrock?** **No se puede usar** (13.4, 26-12-2026): el plan Free excluye las ofertas de Marketplace y todos los Claude salen con `agreementAvailability` `NOT_AVAILABLE` (403 «not available for this account»). Nova y los modelos que no van por Marketplace sí están disponibles. La 13 sigue en Free sin Claude; pasar a Paid queda como idea aparcada (13 B, `plan-fases.md`).
- [x] **Coste real de la capa base de las tres nubes** (medido el 26-12-2026, del 01-12 al 26-12, con solo la capa base encendida: **Azure 0,016 €** (presupuesto de la capa base: 0,0156 € de 1 €), **AWS 0,007 €** (0,008 $ de gasto real en el presupuesto mensual, a 0,91 €/$) y **GCP por debajo de 0,01 €** (el barrido lee un 0,09 % del presupuesto). Las tres, muy por debajo de 1 € al mes; nada pasa a efímero. Leído en los presupuestos, sin Cost Explorer, que cobra por llamada. Plan original: desde el 22-12-2026, con dos o tres días de datos; sin coste): Cost Explorer por servicio en AWS (no hay filtro por etiqueta en el plan Free), Cost Management filtrado por `layer = base` en Azure e informe de facturación por etiqueta en GCP. Confirmar que cada nube queda por debajo de 1 € al mes; si no, el recurso que lo supere pasa a efímero.

### Punto de retomada de la coordinación (pausa del 02-01-2027)

Las tres fases se paran sin nada efímero encendido (comprobado ese día en las tres nubes). El detalle
de cada una está en la sección "Punto de retomada" de su PR.

| Fase | PR | Siguiente paso |
|---|---|---|
| 13 (AWS) | #52 | Segundo despliegue de la 13.7 (3): ráfaga, rechazos de `POST /cases` y los dos workers despertados a la vez |
| 14 B (Azure) | #50 | Comprobar que un worker sin permiso se reinicia (#100) y seguir con la 14 B.9 |
| 15 (GCP) | #93 | 15.6, PostgreSQL y `ticketing_api` en local |

**Al volver, en este orden:** fusionar las PR de arreglos que queden (#99, #100 y #101, seguidas:
cada fusión cancela la CI anterior de `main`), renovar los accesos de las tres CLI, leer costes y
recursos, pasar los digests nuevos a cada sesión y reanudar. Cada `apply` necesita el permiso de Sergio.

**Reglas mientras dure el trabajo en paralelo:**

- ⚠️ No lanzar `terraform-aws` con `apply` desde `main` hasta fusionar la #52: propondría borrar lo
  que se ha desplegado desde `fase/13`.
- En GCP no se despliegan workers hasta que la #100 esté en `main`, ni AlloyDB, Memorystore, Kafka o
  el balanceador hasta que lleven la etiqueta efímera: sin ella, el barrido no los borra.
- `scripts/grant_postgres_principal.py`, de uno en uno: en paralelo falla con `tuple concurrently updated`.
- Con algo efímero encendido, el portátil no se suspende. El barrido es la red de seguridad, no el plan.

**Código común por proponer, en PR pequeñas:**

- [ ] `HttpTicketingClient` con ID token de Google (`TICKETING_API__IDENTITY`; la hace la 15, pendiente
  del permiso de Sergio). Un 401 o 403 no puede salir como `rejected` (el agente diría que el
  reembolso está denegado) ni como pasajero (reintentaría).
- [ ] Tabla común de permisos de PostgreSQL por servicio, cuando se fusione la #50. Quien añade al
  outbox necesita `SELECT (id)` sobre `outbox_events`.
- [ ] `parent-child` en PostgreSQL sin pedir los padres uno a uno (medido en la 13.6).
- [ ] Casos escalados sin necesidad: `ungrounded_refund_claim` y `out_of_scope`.
- [ ] Umbral de la caché semántica con Titan (con coste).
- [ ] Documentar que el límite de cuota es por réplica, y conectar con los especialistas A2A al primer
  uso, no al arrancar.
