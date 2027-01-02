# Fase 14 B · Despliegue espejo en Azure (suscripción personal)

**Objetivo:** el mismo sistema que se probó en la [14 A](fase-14-a-azure-creditos.md), desplegado
en la suscripción personal de pago por uso. Lo que cuesta céntimos se queda entre sesiones (**1 €
por periodo**) y lo caro se crea y se destruye en la misma sesión (**10 € por fase**), con el
alcance del [checkpoint S→13](fase-13-s-checkpoint.md). Rama `fase/14-b`, en su propio worktree.

| Subfase | Commit | Qué |
|---|---|---|
| 14 B.1 | `6206d01` | `azurerm` 5.x, estado remoto en Blob Storage, capa base con dos presupuestos (1 € de la capa base y 10 € de la fase) y MFA obligatoria en la suscripción |
| 14 B.2 | `35bdb35` | Red de seguridad en la nube: barrido en Functions Flex (simulacro), App Configuration Free + Key Vault, Log Analytics y App Insights con tope de 0,1 GB/día, y alertas de log detrás de su propio interruptor |
| 14 B.3 y 14 B.4 | `2af5ed5` | Imágenes de GHCR comprobadas (plataformas y firma); Foundry por token, Content Safety, Language y Document Intelligence F0, y Cosmos DB en la capa gratuita con 1000 RU/s en el contenedor |
| 14 B.5 | `a22348e` y `bdfa4cf` | `edge_api` y `retrieval` en Container Apps (escala a cero) en una VNet con service endpoint a Cosmos, collector sidecar con identidad gestionada, `/ask` y `/ask/stream` medidos; corregidos la IP del cliente (rango de Envoy) y los logs del entorno (Azure Monitor). Corpus indexado en Cosmos |
| 14 B.6 | `7038e9e` y `d43b229` | Paquetes reproducibles de las Functions y espera humana en Durable Functions, medida de punta a punta |
| 14 B.7 | `7514f53`, `6c1efe8` y `eadc953` | Aplicaciones de Entra ID, OBO real y Entra delante de la espera humana |
| 14 B.8a | `0aba9be`, `3ba7397` y `ce68b44` | Retrieval contra PostgreSQL (DiskANN) y AI Search por private endpoints, con el golden contra lo desplegado |
| 14 B.8b | `e0edf66`, `d4c5a0a` y `60cacea` | `ticketing_api`, servidores MCP y gateway con OBO sin secreto; primera llamada de 121,5 s y error a 7,7 s |
| 14 B.6b | `82beb5c` | Agentes con colas y A2A, solo código: workers con KEDA, tres especialistas internos con Entra ID y permisos por papel. Sin desplegar |
| 14 B.6c | ✅ | Agentes desplegados y medidos: 20 casos de 20, arranque en frío, ráfaga, rechazos con tokens reales y coste por caso. |

## Parte sin coste (PR #42)

Sergio decidió el 20-12-2026 fusionar la parte sin coste de cada fase y dejar lo efímero para
una PR nueva de la misma fase. Fusionada el 20-12-2026 (`6c3dc34`); la fase sigue en la rama
`fase/14-b` con una PR nueva desde la 14 B.5. Lo que entra en `main` con esta PR coincide con lo aplicado: el
`plan` de `default.tfvars` no crea ni borra nada.

| Qué queda en `main` | Estado en la suscripción personal | |
|---|---|---|
| Estado remoto (`azure-state`) y capa base con dos presupuestos (14 B.1) | Aplicado, capa base | ✅ |
| Barrido en Functions Flex (simulacro), App Configuration Free + Key Vault, Log Analytics y App Insights con 0,1 GB/día (14 B.2) | Aplicado, capa base | ✅ |
| Foundry por token, Content Safety, Language y Document Intelligence F0, Cosmos DB en la capa gratuita (14 B.4) | Aplicado, capa base; corpus de conocimiento indexado (116 documentos) | ✅ |
| Alertas de log (`log_alerts_enabled`) | Apagadas: cobran por evaluación | ✅ |
| Container Apps de la 14 B.5 (`container_apps_enabled`) | Código con tests de `plan`, **sin aplicar**: pendiente de validar en la nube | ⚠️ |

| `plan` de cierre (`-var-file=default.tfvars`, 20-12-2026) | Resultado | |
|---|---|---|
| Recursos a crear o borrar | 0 y 0 | ✅ |
| Cambios en sitio | 2, conocidos: `AzureWebJobsStorage = ""` del barrido (decisión de la 14 A.9, sin `ignore_changes`) y la capability de full-text de Cosmos (ver 14 B.4) | ⚠️ |

**Coste de la capa base**, medido en Cost Management el 20-12-2026 (el día 20, incompleto: los
datos llegan con 8–24 h de retraso):

| Día | Coste | Qué |
|---|---|---|
| 19-12-2026 | 0,00003 € | Storage del estado y Service Bus Basic |
| 20-12-2026 (parcial) | 0,0004 € | Storage y Key Vault; Cosmos DB, Log Analytics, Functions y App Configuration a 0 € |

Esperado: < 0,02 €/día con todo lo de la capa base, < 0,60 € al mes frente al presupuesto de 1 €.
Cosmos DB a 0 € confirma que la capa gratuita se aplica. Con días completos:
[coste real de diciembre](#coste-real-de-diciembre-medido-el-01-01-2027).

**Aviso para la 14 A (carpeta principal).** Al fusionar, `versions.tf` trae `backend "azurerm"
{}`. Antes de cualquier `terraform` del workspace `creditos` en la carpeta principal hay que crear
allí `infra/terraform/azure/backend_override.tf` (ignorado por Git) con `backend "local" {}`. Sin
él, Terraform intentaría migrar el estado local de la 14 A al backend remoto de la suscripción
personal. Detalle en la [14 B.1](#14-b1--capa-base-y-estado-remoto).

## Arquitectura

```mermaid
flowchart LR
  Dev["Portátil (az login con MFA)"] -->|"terraform init -backend-config"| ST["Estado remoto (azure-state)"]
  Dev -->|"plan y apply"| RG["Grupo del proyecto"]
  ST -.->|"un blob por módulo y workspace"| RG
  RG --> B10["Presupuesto de la fase"]
  RG --> SWP["Barrido (Functions Flex, cada hora)"]
  SWP -.->|"lee el gasto"| B10
  SWP -.->|"lee el flag sweeper-apply"| APPCS["App Configuration Free"]
  SWP -->|"logs con Entra ID"| APPI["App Insights y Log Analytics (0,1 GB/día)"]
  RG --> AIF["Foundry (pago por token) y F0"]
  RG --> COS["Cosmos DB, capa gratuita (1000 RU/s)"]
  GHCR["Imágenes en GHCR (firmadas)"] -.->|"14 B.5"| RG
  SUB["Suscripción personal"] --> B1["Presupuesto de la capa base"]
  B1 -.->|"layer = base"| RG
  B1 -.->|"layer = base"| ST
```

| Pieza | Dónde vive |
|---|---|
| Storage del estado (sin claves, versionado, `prevent_destroy`) | `infra/terraform/azure-state` (`rg-genaipocs-dev-tfstate`, `stgenaipocsdevtfswc002`) |
| Configuración del backend | `infra/terraform/azure-state/backend.hcl` y `infra/terraform/azure/backend.hcl` |
| Resource providers que registra el proveedor | `infra/terraform/azure/versions.tf` (`resource_providers_to_register`) |
| Presupuesto de la fase (10 €, lo lee el barrido) | `azurerm_consumption_budget_resource_group.monthly` en `infra/terraform/azure/main.tf` |
| Presupuesto de la capa base (1 €, `layer = base` en la suscripción) | `azurerm_consumption_budget_subscription.base` en `infra/terraform/azure/main.tf` |
| Variables de la 14 B (suscripción, correo, instancia `002`, flags) | `infra/terraform/azure/default.tfvars` (`-var-file`, desde la 14 B.2) y `infra/terraform/azure-state/terraform.tfvars` (ignorados por Git) |
| Barrido, App Configuration y observabilidad | `sweeper.tf`, `app_config.tf` y `observability.tf` (de la 14 A; en la 14 B.2, `log_alerts_enabled`) |
| Cosmos DB en la capa gratuita | `cosmos.tf` (`cosmos_free_tier`, 14 B.4) |
| Tests simulados | `infra/terraform/azure-state/tests/state.tftest.hcl` e `infra/terraform/azure/tests/{workspace,log_alerts,cosmos}.tftest.hcl` |

## 1. Qué se construye

### 14 B.1 · Capa base y estado remoto

**`azurerm` 4.81 → 5.16.** La 14 A dejó el cambio de versión para cuando hubiera backend remoto.
Con el estado vacío no hay nada que migrar, así que es el momento más barato. La [guía de la
5.0](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/guides/5.0-upgrade-guide)
trae dos tipos de cambio:

- **Los que detecta `validate`:** `service_bus_queue_endpoint_id` → `service_bus_queue_id` en la
  suscripción de Event Grid (`document_events.tf`), y `rbac_authorization_enabled`, ahora
  obligatorio en Key Vault (`llmops.tf`; se deja en `false` porque Azure ML usa access policies).
- **Los que no detecta:** el proveedor **ya no registra** los ~60 resource providers al arrancar
  (`resource_provider_registrations` pasa de `legacy` a `none`). Ahora `versions.tf` lista los 19
  que usa el módulo, y `azure-state` solo `Microsoft.Storage`. Además, la región se valida en el
  `apply` y no en el `plan`, y `azurerm_container_app_environment` necesita
  `logs_destination = "log-analytics"` para enviar logs (se revisa en la subfase de Container Apps).

**Estado remoto.** Es un módulo aparte, `azure-state`, para que el estado sobreviva a un `destroy`
del módulo `azure`. Además, los worktrees no comparten el estado local. Se arranca así:

```bash
export AZURE_CONFIG_DIR="$USERPROFILE/.azure-genaipocs"
cd infra/terraform/azure-state
# 1. Primera vez: estado local con un backend_override.tf (ignorado por Git)
printf 'terraform {\n  backend "local" {}\n}\n' > backend_override.tf
terraform init && terraform plan -out=state.tfplan && terraform apply state.tfplan
# 2. Se borra el override y el estado se migra a su propio Storage
rm backend_override.tf state.tfplan
terraform init -migrate-state -force-copy -backend-config=backend.hcl
# 3. El módulo principal, con el mismo backend (un blob por workspace)
cd ../azure && terraform init -reconfigure -backend-config=backend.hcl
```

**La 14 A sigue en local.** Su estado (workspace `creditos`, otra suscripción en otro tenant) se
queda en la carpeta principal del repo. Después de fusionar esta rama, allí se crea un
`backend_override.tf` con `backend "local" {}` antes de cualquier `terraform`. Así el bloque
`backend "azurerm" {}` no intenta migrar ese estado a la suscripción personal.

**Dos presupuestos (cambio del plan).** Hasta ahora había uno por grupo de recursos. Con la capa
sin coste del checkpoint S→13 hacen falta dos:

| Presupuesto | Ámbito | Tope | Qué cuenta | Quién lo usa |
|---|---|---|---|---|
| `budget-genaipocs-dev` | Grupo `rg-genaipocs-dev` | 10 €/mes | Todo el proyecto (base y efímero) | El barrido: por encima del 90 %, borra la capa efímera |
| `budget-genaipocs-dev-base` | Suscripción, filtro `layer = base` | 1 €/mes | Lo que se queda entre sesiones, también el Storage del estado (otro grupo) | Solo avisa: si proyecta más de 1 €, ese recurso pasa a efímero |

Los dos avisan al 50, 90 y 100 % del gasto real y al 100 % de la previsión, y cuentan por mes
natural desde el 01-12-2026. `base_budget_limit_eur = 0` (el valor por defecto) no crea el segundo,
así que la 14 A no cambia.

**Instancia `002`.** Los nombres CAF globales con `001` siguen ocupados por la capa base de la 14 A
(otra suscripción): `az servicebus namespace exists --name sb-genaipocs-dev-swc-001` devuelve
`NameInUse`. Como dice la regla del repo, se sube la instancia en todos los recursos, no solo en el
que choca.

### 14 B.2 · Red de seguridad, configuración y observabilidad

Todo es código de la 14 A (`sweeper.tf`, `app_config.tf`, `observability.tf`); la 14 B.2 lo
enciende en la suscripción personal como **capa base** (`layer = base`), sin tocar el núcleo del
barrido (`config.py` y `policy.py` son comunes a las tres nubes desde la PR #46).

- **Barrido en simulacro** (`sweeper_enabled = true`, `sweeper_apply = false`): Function App Flex
  Consumption con identidad propia y un rol que solo lee y borra en el grupo. El modo borrado lo
  decide el feature flag `sweeper-apply` de App Configuration, que se cambia sin redesplegar.
- **App Configuration Free + Key Vault** (`app_config_enabled = true`): las claves de la
  infraestructura las publica Terraform; los secretos irán en Key Vault cuando haga falta alguno.
- **Observabilidad con tope** (`observability_enabled = true`, `observability_daily_cap_gb =
  0.1`): 3 GB al mes como mucho, por debajo de los 5 GB gratis de la cuenta de facturación.
- **Alertas de log apagadas** (`log_alerts_enabled`, nuevo, `false` por defecto): las dos reglas
  KQL cobran por evaluación aunque no haya tráfico (0,46 €/mes cada una a 15 min, medido en la
  14 A). Se encienden solo en las sesiones con carga. El workspace, App Insights y el action group
  no cuestan en reposo y se quedan.
- **`default.tfvars` en lugar de `terraform.tfvars`:** `terraform test` carga `terraform.tfvars`
  si existe, y con la instancia `002` y los flags encendidos fallaban 9 tests en local (en la CI
  pasaban, porque allí no está). Ahora sigue la regla de la 14 A.1, un `<workspace>.tfvars` por
  workspace (`default` = suscripción personal) y el `plan` con `-var-file=default.tfvars`.

```bash
export AZURE_CONFIG_DIR="$USERPROFILE/.azure-genaipocs"
cd infra/terraform/azure
terraform plan -var-file=default.tfvars -out=b2.tfplan   # leer el plan; después, aparte (regla 7):
terraform apply b2.tfplan
# paquete con dependencias para Linux, sin compilación remota (como en la 14 A.9)
uv pip install --target .tmp/sweeper-pkg/.python_packages/lib/site-packages \
  --python-platform x86_64-manylinux_2_28 --python-version 3.12 --only-binary :all: \
  "azure-functions>=1.25,<2" "azure-identity>=1.19" "httpx>=0.27"
# + function_app.py, host.json y src/cloud_sweeper en la raíz del zip
az functionapp deployment source config-zip -g rg-genaipocs-dev -n func-swp-genaipocs-dev-swc-002 \
  --src .tmp/sweeper.zip --build-remote false
# lanzarlo a mano: POST https://<host>/admin/functions/sweep con la clave maestra (x-functions-key);
# el host de Flex lleva un sufijo propio: az resource show ... --query properties.defaultHostName
```

### 14 B.3 · Imágenes de GHCR

Las publica y firma la CI de `main` (PR #43 y #45 de coordinación; aquí no se toca `ci.yml`). La
14 B.3 comprueba desde fuera lo que va a usar Container Apps en la 14 B.5: que cada imagen trae
las dos arquitecturas y que la firma es de este repo y de `main`. Sin coste: GHCR es público y la
API del registro no pide credenciales para leer.

- **Plataformas:** el índice OCI de `latest` (`/v2/<repo>/manifests/latest`).
- **Firma:** cosign 3 ya no deja una etiqueta `.sig`, sino un *bundle* de Sigstore v0.3 como
  *referrer* OCI. GHCR no implementa la API de referrers (`404`), así que se lee la etiqueta de
  reserva `sha256-<digest>` y, de ahí, el bundle: sobre DSSE con una declaración in-toto, el
  certificado de Fulcio y la entrada de Rekor.

### 14 B.4 · Foundry, servicios F0 y Cosmos DB en la capa gratuita

- **Foundry por token** (`foundry_enabled = true`): cuenta AI Services S0, proyecto y los 4
  despliegues DataZoneStandard de la 14 A. La suscripción personal tiene **100 K TPM por modelo**
  (no 1.100 K como la de la 14 A), así que `default.tfvars` baja las capacidades a 100 K (chat,
  barato y juez) y 50 K (embeddings). La capacidad solo limita: no se paga.
- **F0** (`content_safety_enabled`, `language_enabled`, `document_parsing_enabled`): uno de cada
  por suscripción, gratis con su cuota mensual.
- **Cosmos DB en la capa gratuita** (`cosmos_free_tier`, nuevo, `false` por defecto): 1000 RU/s y
  25 GB gratis para siempre, una cuenta por suscripción. Solo existe con throughput aprovisionado,
  así que la cuenta deja de ser serverless. Las 1000 RU/s van **en el contenedor**: en la base de
  datos (compartidas), Cosmos rechaza el índice vectorial.

### 14 B.5 · Servicios en Container Apps

- **Qué se despliega** (`container_apps_enabled`): `edge_api` y `retrieval` con la imagen
  `azure-sha-<7>` de GHCR, fijada por digest. Escalan a cero y llaman a Cosmos (búsqueda híbrida) y
  a Foundry (embeddings y, con `edge_answer_mode = "generative"`, `/ask/stream`) con la identidad
  asignada por el sistema. Los servidores MCP pasan a la 14 B.7 (**cambio del plan**): necesitan
  las App Registrations y `ticketing_api` con PostgreSQL (14 B.8).
- **Red (decisión de Sergio):** el entorno usa workload profiles (solo el perfil Consumption) en
  una subred /27 delegada con **service endpoint** de Cosmos DB. La cuenta admite esa subred y la
  IP de quien despliega. Sin VNet, las IPs de salida de Container Apps cambian y no se pueden fijar
  en el firewall; el private endpoint cobra además el cargo de gestión del plan dedicado. Coste: el
  balanceador estándar y las IPs públicas del entorno (~0,04 €/h según la página de precios), así
  que es efímero.
- **Entrada:** HTTPS de Container Apps, limitada a `container_apps_allowed_cidrs` hasta Front Door
  + WAF (14 B.9); con dos redes (casa y móvil), las dos IPs. Cosmos suma las suyas con
  `cosmos_extra_client_cidrs` (nueva). El edge confía en `X-Forwarded-For` solo si llega de Envoy:
  `--forwarded-allow-ips 100.100.0.0/17`, el rango que reserva un entorno con workload profiles
  (medido: no es la subred, ver resultados).
- **Telemetría:** collector OTLP como sidecar con `--config=env:OTELCOL_CONFIG` (la misma
  `infra/otel/collector-azure.yaml`, sin volúmenes) y el rol *Monitoring Metrics Publisher*.
- **Logs del entorno:** `logs_destination = "azure-monitor"` y un diagnostic setting con
  `ContainerAppConsoleLogs` y `ContainerAppSystemLogs` hacia el workspace de la capa base. El
  destino `log-analytics` escribe con la clave compartida del workspace, desactivada (solo Entra ID).
- **Resource providers:** `Microsoft.Network` entra en la lista de `versions.tf` (VNet y subred).
- **Imágenes por nube:** las de GHCR no traían ningún SDK de nube (`uv sync --package <servicio>`
  sin extras). La coordinadora añadió extras `azure`, `aws` y `gcp` y una variante por nube
  (PR #48): `genaipocs-edge-api:azure-sha-07dc61c`.

```bash
# Corpus de conocimiento en Cosmos DB (una vez; el ledger sigue en el PostgreSQL local)
docker compose up -d
export INDEXER__VECTOR_STORE=cosmos INDEXER__EMBEDDINGS=azure COSMOS__EMULATOR=false \
  COSMOS__ENDPOINT=<output cosmos.endpoint> AZURE_OPENAI__ENDPOINT=<output azure_openai_endpoint>
uv run python -m indexer.forget_ledger cosmos   # el ledger recordaba la ingesta en el emulador
uv run python -m indexer.producer --source data/synthetic/knowledge-classified.jsonl
uv run python -m indexer.worker                  # Ctrl+C con la cola vacía
```

### 14 B.6 · Paquetes de las Functions y espera humana en Durable Functions

Decisión de Sergio (26-12-2026): partir la 14 B.6 (**cambio del plan**). Los workers del flujo
asíncrono con KEDA y A2A con Entra ID necesitan PostgreSQL (outbox y casos, 14 B.8),
`ticketing_api` y las App Registrations (14 B.7): van detrás de esas dos subfases. Ahora, lo que
no depende de ellas:

- **Paquetes reproducibles** (`scripts/build_azure_functions.py`): hasta ahora el zip se montaba a
  mano en `.tmp/`, con `pip install` sin versiones y el barrido entero (con los adaptadores de AWS
  y GCP). El script recorre los `import` desde `function_app.py`, también los de dentro de
  funciones (el barrido importa `azure.identity` al ejecutarse) y los que se cargan por nombre
  (`cloud_sweeper.azure`); instala las versiones de `uv.lock` para Linux x86_64 y Python 3.12, y
  deja el zip con fecha fija y la huella de su contenido. `--smoke` carga la app desde el zip y
  compara sus funciones con las esperadas: en la 14 A, cuatro despliegues quedaron con 0 funciones
  y solo se vio en App Insights. Tests: `evals/tests/test_build_azure_functions.py`.
- **Workflow solo de Azure** (`.github/workflows/functions-azure.yml`): en cada PR que toca el
  barrido, la revisión o el script, construye los dos zips con `--smoke` y los publica como
  artefacto. Sin nube ni secretos: el despliegue sigue a mano con Entra ID.
- **Espera humana efímera** (`case_review.tf`): el sondeo de Durable sobre Azure Storage costó
  0,03 €/día sin ningún caso en la 14 A (~1 € al mes, todo el tope de la capa base), así que la
  Function App, su plan, su Storage y su identidad pasan a la capa efímera. Las colas son del
  namespace de la capa base y no cobran en reposo.

```bash
uv run --no-project python scripts/build_azure_functions.py            # build/azure-functions/{sweeper,review}.zip
az functionapp deployment source config-zip -g rg-genaipocs-dev -n <app> \
  --src build/azure-functions/<sweeper|review>.zip --build-remote false
```

### 14 B.7 · Identidad: OBO real y Entra ID delante de la espera humana

Decisión de Sergio (26-12-2026): los servidores MCP en Container Apps van con la 14 B.8, que trae
PostgreSQL y `ticketing_api` (una sola sesión con el entorno de Container Apps). En la 14 B.7, lo
que solo necesita Entra ID:

- **Módulo `azure-identity` aplicado en el tenant personal**: los tres servidores MCP y el gateway
  de la S.6 (OBO), y una aplicación nueva, `genaipocs-case-review` (`case_review.tf`), con el rol
  `Reviews.Decide` y `app_role_assignment_required`: Entra solo emite el token a quien tiene el rol
  asignado. Estado local (`terraform.tfvars` y `*.tfstate` ignorados), como decidió la S.6: son
  objetos del tenant, gratis y duraderos, que no se destruyen con cada sesión.
- **App ID URI con el tenant** (`api://<tenant>/genaipocs-mcp/<servidor>`, `.../genaipocs-mcp-gateway`
  y `.../genaipocs-case-review`): la política por defecto de Entra rechaza un App ID URI nuevo sin
  el ID del tenant, un dominio verificado o el app ID (ver resultados). Los outputs
  `mcp_audience_template` y `gateway_app_id_uri` dan `MCP__AUDIENCE_TEMPLATE` y
  `MCP__GATEWAY_AUTH__AUDIENCE`; como la audiencia del gateway no sale de la plantilla, el gateway
  necesita también `MCP__GATEWAY_AUTH__ISSUER` y `MCP__GATEWAY_AUTH__JWKS_URI` (los de Entra).
- **Sin clave de función en `decide`** (secreto estático de la S.3, ASI03): con
  `case_review_entra_client_id`, la Function App lleva la autenticación de App Service (tokens
  v1, emisor `sts.windows.net`, audiencia `api://<tenant>/genaipocs-case-review`, 401 sin token) y
  `REVIEW_DECIDE_AUTH=entra`, que deja la función anónima. Las dos cosas van con la misma
  variable: sin la autenticación delante, cualquiera podría mandar la cabecera del principal.
- **Quién decide sale del token, no del cuerpo**: `decide` lee `X-MS-CLIENT-PRINCIPAL` (la pone la
  autenticación de App Service y quita la del cliente), exige `Reviews.Decide` (403 sin él) y pone
  `reviewer = entra:<oid>`. Antes, el `reviewer` lo escribía quien llamaba con la clave.
- **La consola del orquestador con token**: `ORCHESTRATOR__REVIEW_AZURE_TOKEN_SCOPE`
  (`api://<tenant>/genaipocs-case-review/.default`) pide el token con `DefaultAzureCredential` (la CLI en
  local; la identidad gestionada del orquestador en Azure) y lo manda como `Bearer`. Clave y token a
  la vez no arrancan.

Tests: `services/review_functions/tests/test_entra_decide.py`,
`services/orchestrator/tests/test_review_callbacks.py` y los `plan` simulados de
`infra/terraform/azure/tests/case_review.tftest.hcl` y `infra/terraform/azure-identity/tests/obo.tftest.hcl`.

```bash
export AZURE_CONFIG_DIR="$USERPROFILE/.azure-genaipocs"
# e2e.tfvars (local; no terraform.tfvars, que `terraform test` cargaría): gateway_secret_enabled,
# test_client_ids (CLI de Azure) y case_reviewer_object_ids
terraform -chdir=infra/terraform/azure-identity plan -var-file=e2e.tfvars -out=id.tfplan   # leer; después, apply id.tfplan
# default.tfvars del módulo azure: case_review_entra_client_id = output case_review_client_id
export ORCHESTRATOR__REVIEW_AZURE_TOKEN_SCOPE=$(terraform -chdir=infra/terraform/azure-identity output -raw case_review_app_id_uri)/.default
uv run python -m orchestrator.cases decide --notice aviso.json --approve --reviewer ops-ana
```

### 14 B.8a · Retrieval desplegado contra PostgreSQL y AI Search, por private endpoints

Sergio partió la 14 B.8 el 26-12-2026 (cambio del plan). La 14 B.8a es lo que la 14 A no midió: el
servicio `retrieval` **desplegado** (imagen de GHCR, identidad gestionada, red privada) contra las
tres bases de Azure, con el mismo golden. La 14 A midió las bases desde el portátil. La 14 B.8b
llevará `ticketing_api`, los servidores MCP y el gateway a Container Apps (la imagen de
`ticketing_api` la publica la coordinadora, PR #64), y AKS, si entra.

- **Red** (`private_data.tf`): ni Flexible Server ni AI Search admiten service endpoint (Cosmos
  sí, 14 B.5), y la salida del entorno no tiene IP fija. Sergio eligió **private endpoints**
  frente a un NAT gateway con IP fija (~0,04 €/h y tráfico por Internet) o abrirlos a cualquier
  servicio de Azure. Una subred `snet-data` (segundo /27 de la VNet, sin delegar) con un endpoint
  por servicio y las zonas `privatelink.postgres.database.azure.com` y
  `privatelink.search.windows.net` enlazadas a la VNet: desde dentro, el nombre público resuelve a
  la IP privada. El endpoint está en `swedencentral` y AI Search en `francecentral`: un private
  endpoint puede apuntar a otra región.
- **Acceso público, solo para quien despliega**: reglas de PostgreSQL para las dos redes de Sergio
  (`vector_db_extra_client_cidrs`) y `allowed_ips` de AI Search (`search_allowed_cidrs`, con
  `AzureServices` para Foundry IQ y el carril A). Las migraciones, la indexación y las evals
  salen del portátil.
- **Un retrieval por backend**: `rtv` (Cosmos, 14 B.5), `rtvpg` (`pgvector` con DiskANN) y
  `rtvsrch` (`azure_search`), con la misma imagen (`azure-sha-b7aad0e`, con el arreglo #61 de los
  filtros) y los mismos embeddings.
- **PostgreSQL sin contraseñas ni administradores de más**: la identidad de `rtvpg` entra con un
  rol de solo lectura que crea `scripts/grant_postgres_principal.py` como administrador de Entra
  (`pgaadauth_create_principal_with_oid` en la base `postgres` y `GRANT SELECT` en `genaipocs`).
  Terraform no ejecuta SQL. AI Search: `Search Index Data Reader` para `rtvsrch`.
- **Evals contra lo desplegado** (`rag_evals.deployed_eval`): el golden v2 por
  `POST /search/<estrategia>` con las métricas de `retrieval_eval`. Un test compara el servicio
  local por ASGI con el mismo servicio en proceso: si el contrato HTTP pierde un campo, las
  métricas dejan de coincidir. Sirve también para la 13 y la 15 (ajustes de la coordinadora):
  dry-run con estimación por defecto y `--budget-eur` obligatorio con `--apply`, token opcional
  por objetivo leído de una variable de entorno, y golden y fecha en el informe, que nunca lleva la
  URL (el repo es público). Si falla un objetivo, el informe conserva los demás y sale con error.

```bash
terraform -chdir=infra/terraform/azure plan -var-file=default.tfvars -out=b8a.tfplan   # leer; después, apply
source .tmp/env_14b8a.sh   # POSTGRES__* de administrador, AZURE_SEARCH__*, broker local (ignorado por Git)
uv run alembic -c packages/genaipocs_core/alembic.ini upgrade head
uv run python scripts/provision_vector_index.py --index diskann --apply
uv run python scripts/provision_search_index.py --apply
INDEXER__EMBEDDINGS=azure INDEXER__VECTOR_STORE=pgvector uv run python -m indexer.worker   # y =azure_search
uv run python -m indexer.producer --source data/synthetic/knowledge-classified.jsonl
uv run python scripts/grant_postgres_principal.py --app <ca-rtvpg-...> --resource-group <grupo> --apply
uv run python -m rag_evals.deployed_eval --cloud azure --target azure-cosmos=<url rtv> \
  --target azure-pgvector=<url rtvpg> --target azure-search=<url rtvsrch> --apply --budget-eur 0.10
```

### 14 B.8b · ticketing_api, servidores MCP y gateway, con OBO sin secreto

El agente solo ve un endpoint MCP; detrás, cada servidor recibe un token propio del usuario. Lo que
la 14 B.7 probó desde el portátil, ahora desplegado y sin ningún secreto de cliente.

```mermaid
flowchart LR
  U["Cliente con token de Entra<br/>(aud = gateway)"] -->|HTTPS, solo IPs permitidas| G["Gateway MCP<br/>(ingress pública)"]
  G -->|"token de la identidad gestionada<br/>+ token del usuario (OBO)"| E["Entra ID"]
  E -->|"token por servidor<br/>(su aud, su scope)"| G
  G -->|ingress interna| M["MCP catalog, ticketing y refunds"]
  M -->|ingress interna| T["ticketing_api"]
  T -->|private endpoint, rol propio| P["PostgreSQL Flexible"]
```

- **Solo el gateway es público** (`mcp_apps.tf`). `ticketing_api` no autentica: es una API interna, y
  con ingress interna no se alcanza desde fuera del entorno. Los servidores MCP, igual.
- **OBO sin secreto.** El gateway se identifica en Entra con el token de una identidad gestionada
  (`MCP__ENTRA__MANAGED_IDENTITY_CLIENT_ID`) y una credencial federada en `azure-identity`. Tiene
  que ser una identidad **asignada por el usuario**: Entra no admite ahí la del sistema. Es gratis y
  tiene su propio interruptor, para que la credencial federada sobreviva a las sesiones. El secreto
  de cliente se queda solo para la prueba desde el portátil.
- **Mínimo privilegio.** `ticketing_api` y los MCP no tienen roles de Foundry ni de Cosmos. En
  PostgreSQL, el perfil `ticketing` de `grant_postgres_principal.py` lee sus tablas, inserta pedidos y
  reembolsos, y solo cambia dos columnas (`orders.status` y `sessions.available`). Un test de
  integración ejecuta la compra y el reembolso con ese rol y comprueba lo que el servidor rechaza.
- **MCP sin sesiones en memoria** (`FASTMCP_STATELESS_HTTP=true`) **y una réplica como máximo.** Con la
  sesión en memoria, un cliente la pierde al escalar a cero o al cambiar de revisión (medido abajo).
  La réplica única sigue porque el consentimiento OAuth del partner también vive en memoria.
- **Una sola lista de redes, con nombre** (`client_cidrs = { casa = ..., movil = ... }`), en lugar de cinco
  variables repetidas. El nombre se ve en las reglas de PostgreSQL y de Container Apps; Cosmos DB y AI
  Search solo admiten la IP. La del móvil la cambia el operador: se sustituye, no se acumula, porque
  la antigua puede ser ya de otra persona.
- **Vínculos usuario → cliente** (`MCP__IDENTITY_LINKS`) como secreto de Container Apps en los
  cuatro, también en `catalog`: con `oid` y sin vínculos no arranca.

**Hecho el 27-12-2026, sin coste** (lo demás de la 14 B.8b sigue sin desplegar):

| Pieza | `plan` | Tiempo | |
|---|---|---|---|
| Identidad gestionada del gateway (`azure`) | 1 nuevo, 2 cambios en sitio de siempre | 108 s | ✅ |
| Credencial federada (`azure-identity`) | 1 nuevo | 23 s | ✅ |
| Secretos de cliente de la aplicación del gateway | — | 0 en Entra | ✅ |

**Ensayo en local antes del `apply` (27-12-2026).** Las imágenes de Azure (`CLOUD=azure`), arrancadas
con las variables que genera `terraform test`, sin tocar la nube:

| Servicio | `/health`, antes → ahora | `/mcp` sin token |
|---|---|---|
| Gateway | ❌ no arranca → ✅ 200 en 4 s | ✅ 401 |
| `catalog`, `ticketing` y `refunds` | ✅ 200 → ✅ 200 en 4 s | ✅ 401 |
| `ticketing_api` | ✅ 200 en 3 s → ✅ 200 en 4 s | No aplica |

**Qué pasó:** `ImportError: aiohttp package is not installed`. Los clientes asíncronos de Azure usan
`aiohttp` y no lo declaran. En el portátil y en `retrieval` llegaba de rebote con LlamaIndex, y por eso
los tests pasaban; la imagen de los MCP no lleva LlamaIndex. Arreglo: declararlo en el extra `azure`.
Desplegado, habría sido una revisión caída en mitad de un `apply` con PostgreSQL ya cobrando.

**Sesión MCP tras reiniciar el servidor** (`catalog` en local, el mismo cliente; medido el 27-12-2026):

| Cliente | Con sesión en memoria | Sin estado |
|---|---|---|
| HTTP directo, con su `Mcp-Session-Id` | ❌ 404 `Session not found` | ✅ 200, 3 tools |
| Cliente de FastMCP | ✅ 3 tools | ✅ 3 tools |

⚠️ El cliente de FastMCP oculta el problema: hay que probar también por HTTP directo.

Antes de dar por bueno el OBO en la nube (medidas de la fase 15): comprobar que `tools/list` del
gateway trae las tools de **los tres** servidores, porque responde 200 aunque falte uno, y medir
aparte la primera llamada, que arranca en cadena el gateway y los servidores.

```bash
# 1. Una vez, sin coste: identidad del gateway y su credencial federada
#    default.tfvars: mcp_gateway_identity_enabled = true
#    e2e.tfvars (azure-identity): gateway_federated_principal_id = output mcp_gateway_identity_principal_id
# 2. Cada sesión: mcp_apps_enabled, container_apps_enabled y vector_db_enabled = true; plan, leer y apply
source .tmp/env_14b8a.sh   # administrador de PostgreSQL
uv run alembic -c packages/genaipocs_core/alembic.ini upgrade head
uv run python scripts/generate_synthetic_data.py --scale small --out .tmp/seed-small   # nunca data/synthetic
uv run python scripts/load_seed.py --data .tmp/seed-small
uv run python scripts/grant_postgres_principal.py --app <ca-tkt-...> --resource-group <grupo> \
  --profile ticketing --apply
```

### 14 B.6b · Agentes con colas y A2A (código, sin desplegar)

Lo que quedó de la 14 B.6: los workers del flujo asíncrono con KEDA y los especialistas como
servicios A2A con Entra ID. Preparado el 01-01-2027 con su Terraform y sus tests; **nada creado en
Azure**.

```mermaid
flowchart LR
    E[support.emails] -->|KEDA| T[ca-triage<br/>triaje + relay]
    T --> DB[(PostgreSQL<br/>casos y outbox)]
    T -->|relay| Q[case.triaged.*]
    Q -->|KEDA| C[ca-cases<br/>orquestador + relay]
    C -->|A2A, token de Entra| R[ca-a2aref<br/>reembolsos]
    C -->|A2A, token de Entra| V[ca-a2acre<br/>creativo]
    C -->|A2A, token de Entra| K[ca-a2akno<br/>conocimiento]
    R & V & K --> M[Foundry]
    R & K --> CO[(Cosmos DB)]
    R & V & K -->|ingress interna| TK[ticketing_api]
    C --> DB
    C -->|relay| O[case.outcomes]
```

| Pieza | Decisión | Por qué |
|---|---|---|
| Workers | Dos: triaje y casos | Con A2A, el de casos solo reenvía y espera; uno por especialista serían dos aplicaciones más sin nada que hacer |
| Escalado | Una regla de KEDA por cola; de 0 a 2 réplicas | Sin mensajes no hay réplicas. El máximo lo ponen la cuota del modelo y las 50 conexiones de un PostgreSQL B1ms |
| Relay del outbox | En los dos workers | Con el relay solo en el triaje, sus réplicas bajarían a cero y los resultados esperarían al siguiente email |
| Especialistas | Ingress interna, escala a cero | Solo los llama el orquestador, desde el mismo entorno |
| Identidad del orquestador | Asignada por el usuario, capa base (0 €) | El rol de Entra se asigna una vez; con la del sistema, cada sesión traería otra identidad |

**Quién puede hacer qué** (un test de Terraform o de PostgreSQL comprueba cada fila):

| Aplicación | Modelo | Cosmos DB | PostgreSQL | Service Bus |
|---|---|---|---|---|
| `ca-triage` | ✅ | ❌ | Casos y outbox | `support.emails`, y publicar |
| `ca-cases` | ❌ | ❌ | Casos, outbox y **decidir** aprobaciones | `case.triaged.*`, y publicar |
| `ca-a2aref`, `ca-a2akno` | ✅ | ✅ lectura | **Pedir** aprobaciones | ❌ |
| `ca-a2acre` | ✅ | ❌ | **Pedir** aprobaciones | ❌ |

Un especialista que se saliera de su papel no puede aprobar su propia petición: el `UPDATE` lo
rechaza el servidor de PostgreSQL, no el código.

**A2A con Entra ID** (`A2A__IDENTITY=azure`, PR #89; aplicaciones y rol en
`infra/terraform/azure-identity/a2a.tf`): una audiencia por especialista, el app role
`cases:handle`, que solo admite aplicaciones, y el object ID del orquestador en la lista. Sin el rol,
Entra no emite ni el token.

⚠️ **Límite del relay con cero réplicas:** si el edge diera de alta los casos, su primer evento quedaría
en el outbox con `ca-triage` apagado: nadie lo publicaría en `support.emails` y KEDA no tendría mensaje
que lo despertase. Hoy no ocurre, porque en Azure el edge tiene `EDGE__CASES_BACKEND=disabled` y los
casos entran directamente por la cola. Antes de activarlo hace falta un relay que no dependa de esa
cola, como la tarea propia que prepara la fase 13.

**Orden del despliegue:** 1) identidad del orquestador (`a2a_identity_enabled`, 0 €); 2) app role en
`azure-identity`, **antes del primer token**: Azure guarda en caché los de las identidades
gestionadas y uno sin el rol seguiría dando `403`; 3) el resto con `queue_workers_enabled`; 4)
migraciones, datos y los perfiles `triage`, `cases` y `specialist` de
`scripts/grant_postgres_principal.py`.

⚠️ **Por comprobar en la nube:** los claims de un token real, los rechazos (sin rol, otra identidad,
otra audiencia), el arranque en frío de la cadena (worker → especialista → `ticketing_api`) y el
coste por caso.

## 2. Resultados

### 14 B.1 (medido el 19-12-2026)

**Comprobaciones previas** (solo lectura):

| Comprobación | Resultado | Consecuencia | |
|---|---|---|---|
| Oferta de la suscripción | `PayAsYouGo_2014-09-01`, `spendingLimit: Off` | No hay servicios gratis de 12 meses (son de la cuenta gratuita): PostgreSQL B1ms y AI Search, efímeros | ✅ |
| Resource providers registrados | 20 de serie, sin `Microsoft.Storage` ni `Microsoft.ServiceBus` | `az storage account check-name` falla con `SubscriptionNotFound` hasta registrar `Microsoft.Storage` | ⚠️ |
| Nombres con la instancia `001` | `sb-genaipocs-dev-swc-001`: `NameInUse` | Instancia `002` en toda la 14 B | ⚠️ |
| Nombres con la instancia `002` | `sb-genaipocs-dev-swc-002`, `stgenaipocsdevswc002` y `stgenaipocsdevtfswc002` libres | — | ✅ |
| `azurerm` 5.16 frente a 4.81 | 2 errores de `validate`; 65/65 `terraform test` tras corregirlos | — | ✅ |

**MFA obligatoria para escribir en ARM.** El primer `apply` falló antes de crear nada:

```text
RequestDisallowedByAzure: Resource 'rg-genaipocs-dev-tfstate' was disallowed by Azure: You are
receiving this error because you tried to create, update or delete Azure resources without
authenticating through MFA.
```

| Intento | Inicio de sesión | `amr` del token | `apply` |
|---|---|---|---|
| 1 | Sesión de `az` anterior | — | ❌ `RequestDisallowedByAzure` |
| 2 | `az logout && az login` (navegador con la sesión de la cuenta abierta) | `["pwd"]` | ❌ Igual |
| 3 | `az login --use-device-code` en una ventana privada, con la verificación en dos pasos de la cuenta Microsoft | `["pwd", "mfa"]` | ✅ |

**Qué pasó:** la cuenta es una cuenta Microsoft personal (`idp: live.com`) invitada en su propio
tenant. Entra ID no le puede pedir el segundo factor: tiene que venir de la propia cuenta Microsoft,
y el navegador reutilizaba la sesión iniciada solo con contraseña. Leer (`plan`) sí funciona sin
MFA. Por eso el `plan` pasa y el fallo sale en el `apply`. Se comprueba así, sin mostrar el token:

```bash
az account get-access-token --query accessToken -o tsv | python -c "import sys,json,base64;p=sys.stdin.read().strip().split('.')[1];p+='='*(-len(p)%4);print(json.loads(base64.urlsafe_b64decode(p))['amr'])"
```

**Aplicado:**

| Paso | Recursos | Duración | Resultado | |
|---|---|---|---|---|
| `plan` de `azure-state` (incluye registrar `Microsoft.Storage`) | 4 a crear | ~6 min | — | ⚠️ |
| `apply` de `azure-state` | Grupo, Storage, contenedor y rol | 91 s | `Apply complete! Resources: 4 added` | ✅ |
| `init -migrate-state` | Estado local → blob `azure-state.tfstate` (16 KB) | < 30 s | `plan` sin cambios | ✅ |
| `plan` de `azure` (registra 19 providers) | 9 a crear | 133 s | — | ✅ |
| `apply` de `azure` | Grupo, Service Bus Basic + cola, Storage de documentos + contenedor, 2 roles y 2 presupuestos | 93 s | `Apply complete! Resources: 9 added`; blob `genaipocs-azure.tfstate` (37 KB) | ✅ |
| `plan` de comprobación | — | — | `No changes` | ✅ |

**Inventario de cierre** (`uv run python -m cloud_sweeper`, simulacro):

| Recurso | Tipo | Capa | Decisión |
|---|---|---|---|
| `sb-genaipocs-dev-swc-002` | Service Bus | base | se queda |
| `stgenaipocsdevswc002` | Storage | base | se queda |
| `stgenaipocsdevtfswc002` (otro grupo, fuera del barrido) | Storage | base | se queda |

Gasto de los dos presupuestos: 0,00 € (`az consumption budget list`). El coste real se mira en
Cost Management a las 24 h.

### 14 B.2 (medido el 20-12-2026)

| Paso | Detalle | Duración | Resultado | |
|---|---|---|---|---|
| `plan` | 29 a crear, 0 cambios, 0 bajas; nada con `layer = ephemeral` | 27 s | — | ✅ |
| `apply` | Barrido (Function App, plan FC1, Storage, identidad, rol propio, 7 roles), App Configuration Free con 7 claves y el flag, Key Vault, Log Analytics, App Insights y action group | 198 s | `Apply complete! Resources: 29 added` | ✅ |
| Paquete del barrido | Construido en local para Linux (25 MB, zip de 7,6 MB); importa y registra la función `sweep` | — | — | ✅ |
| Despliegue (`config-zip`) | Sin compilación remota | 81 s | Función `sweep` indexada | ✅ |
| Ejecución a mano | `POST /admin/functions/sweep` | 3,7 s | `202`; en el log, simulacro con el flag y 11 recursos de la capa base | ✅ |
| `plan` de comprobación | `AzureWebJobsStorage = null` en sitio | — | ⚠️ El de la 14 A: en la app está vacío (como debe); no se aplica |

**Qué dejó el barrido en Log Analytics** (`AppTraces`, consulta con `az rest` a la API de Log
Analytics: `az monitor log-analytics query` pide instalar una extensión):

```text
sweeper {"apply": false, "apply_source": "flag", "budget_exceeded": false, "spend_ratio": 0.0,
         "reasons": {"base": 11}, "to_delete": [], "deleted": [], "refused": {}}
Executed 'Functions.sweep' (Succeeded, Duration=3741ms)
```

| Comprobación | Antes (14 B.1) | Ahora | |
|---|---|---|---|
| Recursos de la capa base que ve el barrido en el grupo | 2 | 11: los 2 de la 14 B.1 y 9 nuevos (roles, claves y el flag no son recursos del grupo) | ✅ |
| Quién decide el modo borrado | `SWEEPER__APPLY` (variable) | Flag `sweeper-apply` (`apply_source: flag`) | ✅ |
| Ingesta de una ejecución (con el arranque en frío) | — | 83 KB en 89 filas; 10 KB son logs HTTP del SDK de Azure | ✅ |
| Previsión de ingesta del barrido | — | ~2 MB/día (24 ejecuciones), < 0,1 GB/mes | ✅ |

**Qué pasó con el host:** en Flex Consumption, `az functionapp show --query defaultHostName`
devuelve vacío y el primer `curl` acabó en `Could not resolve host`. El nombre está en
`properties.defaultHostName` del recurso (`az resource show`) y lleva un sufijo único tras el
nombre de la app.

### 14 B.3 (medido el 20-12-2026)

| Imagen (`latest` = `sha-cc920e4`) | Plataformas | Firma (bundle) | Verificada |
|---|---|---|---|
| `genaipocs-edge-api` (`sha256:17e1ce40…`) | linux/amd64, linux/arm64 | DSSE, sujeto = digest, Rekor | ✅ CI · ⚠️ local |
| `genaipocs-retrieval` (`sha256:048e451b…`) | linux/amd64, linux/arm64 | DSSE, sujeto = digest, Rekor | ✅ CI · ⚠️ local |
| `genaipocs-mcp-servers` (`sha256:068e90c0…`) | linux/amd64, linux/arm64 | DSSE, sujeto = digest, Rekor | ✅ CI · ⚠️ local |
| `genaipocs-agents` (`sha256:bba7b30a…`) | linux/amd64, linux/arm64 | DSSE, sujeto = digest, Rekor | ✅ CI · ⚠️ local |

En los 4 certificados: identidad
`https://github.com/SergioVelmay/GenAI_PoCs/.github/workflows/ci.yml@refs/heads/main`, emisor
`https://token.actions.githubusercontent.com`, emitido por `sigstore-intermediate`. La CI de `main`
(ejecución `50596928576`) dejó `Firmada y verificada` con `cosign verify` sobre los mismos 4
digests.

**Qué pasó con la verificación en local:** sin `cosign` instalado, se probó `sigstore-python` 4.6
(`uvx`, sin instalar nada en el equipo):

```text
sigstore verify github --bundle edge-api.sigstore.json --repository SergioVelmay/GenAI_PoCs \
  --ref refs/heads/main --trigger push sha256:17e1ce40…
ERROR  malformed in-toto statement: subject.0.name  Field required
```

cosign firma la imagen con un sujeto in-toto sin `name` (solo el digest), y `sigstore-python` lo
exige. La verificación criptográfica completa en local necesita `cosign` (decisión aparcada: no se
instala software sin preguntar).

### 14 B.4 (medido el 20-12-2026)

| Paso | Detalle | Duración | Resultado | |
|---|---|---|---|---|
| Cuota de modelos | `az cognitiveservices usage list`: 100 K TPM por modelo Data Zone (luna, terra, sol); 1.000 K embeddings | — | Capacidades bajadas en `default.tfvars` | ⚠️ |
| `plan` | 33 a crear, 1 en sitio (el de siempre del barrido) | 37 s | — | ✅ |
| `apply` | Foundry (6 min 34 s), F0 (13 min 13 s cada uno, en paralelo), Cosmos (1 min 59 s) | 844 s | ❌ 30 de 33: el contenedor de Cosmos falla | ❌ |
| `plan` de corrección | Base de datos recreada (`-replace`, vacía) y 1000 RU/s en el contenedor | — | 16 a crear, 2 en sitio, 1 baja (aprobada) | ⚠️ |
| `apply` de corrección | Base de datos, contenedor y 14 claves de App Configuration | 168 s | `Apply complete! Resources: 16 added, 2 changed, 1 destroyed` | ✅ |

**Qué pasó con el contenedor:**

```text
BadRequest: The Vector Indexing is not supported for shared throughput offer.
Request URI: /dbs/genaipocs/colls
```

La primera versión ponía las 1000 RU/s en la base de datos (compartidas por sus contenedores).
Cosmos no admite el índice vectorial en un contenedor con throughput compartido. Y una base de
datos con throughput compartido no puede quitárselo: había que recrearla (estaba vacía). Con las
1000 RU/s en el contenedor y la base de datos sin throughput, la cuenta se queda en 1000 RU/s.
Dejarlas en las dos habría sumado 2000: 1000 fuera de la capa gratuita (~2 €/día).

| Comprobación (tras la corrección) | Resultado | |
|---|---|---|
| `enableFreeTier` de la cuenta | `true` | ✅ |
| Throughput de la base de datos | No tiene (`NotFound` al leer la oferta) | ✅ |
| Throughput del contenedor | 1000 RU/s | ✅ |
| Despliegues de Foundry | 4 `Succeeded` (DataZoneStandard: 100, 100, 50 y 100 K TPM) | ✅ |
| Servicios F0 | Content Safety, Language y Document Intelligence `Succeeded` | ✅ |
| Barrido en simulacro | 17 recursos de la capa base, 1 sin etiqueta (*Smart Detection*, lo crea App Insights) y nada que borrar | ✅ |
| `plan` de comprobación | 2 cambios en sitio: el del barrido y la capability de full-text | ⚠️ |

**Full-text en español sin la capability de la preview.** El PATCH de
`EnableNoSQLFullTextSearchPreviewFeatures` termina bien, pero la cuenta no la muestra
(`capabilities` vacío), y por eso el `plan` lo propone en cada ejecución. El contenedor se creó
con la política `es-ES` igualmente. Prueba con un ítem (dentro de la capa gratuita, borrado al
terminar):

| Consulta `FullTextContains` | Texto indexado | Coincide | |
|---|---|---|---|
| `text_es`, `reembolsos` | «Solicitud de reembolsos por cancelación del evento» | Sí | ✅ |
| `text_es`, `cancelaciones` | (plural de «cancelación») | Sí: análisis en español | ✅ |
| `text_es`, `reembolso` | (singular de «reembolsos») | No | ⚠️ |
| `text_en`, `refunds` y `cancel` | «Refund request for a cancelled event» | Sí | ✅ |

### 14 B.5 (medido el 20-12-2026 y el 26-12-2026)

| Paso | Detalle | Duración | Resultado | |
|---|---|---|---|---|
| Indexado en Cosmos | 116 documentos, 131 chunks, embeddings de Foundry | 30 s | Cola y DLQ vacías | ✅ |
| Limitación de Cosmos | 3 respuestas `429` (subestado 3200) a 1000 RU/s | — | Reintentadas por el worker: 0 en la DLQ | ⚠️ |
| Retrieval en local contra Cosmos | `POST /search/hybrid` «¿Cómo pido un reembolso de una entrada?» | — | 3 políticas de reembolso en español (RRF del motor) | ✅ |
| `terraform test` | 5 runs nuevos (`container_apps.tftest.hcl`); 74 en el módulo | — | `Success! 74 passed, 0 failed` | ✅ |
| `plan` con las imágenes `azure-sha-07dc61c` | 11 a crear, 3 en sitio (Cosmos solo añade la regla de la subred) | — | Sin aplicar el 20-12: la PR #42 se fusiona sin coste | ⚠️ |
| Primer `apply` (26-12) | Falla en la VNet: `MissingSubscriptionRegistration` de `Microsoft.Network` | 99 s | Solo el cambio de siempre del barrido; nada creado | ❌ |
| `apply` tras registrar `Microsoft.Network` | Entorno (15 min 15 s), regla de red de Cosmos (8 min 22 s), 2 apps (20 s) y 6 roles | 1.034 s | `11 added, 3 changed, 0 destroyed` | ✅ |
| Primera petición | `403 RBAC: access denied` de Envoy: la IP pública había cambiado | 0,4–0,9 s | La restricción de entrada funciona | ✅ |
| `apply` de las dos IPs (casa y móvil) | `cosmos_extra_client_cidrs` y dos reglas `Allow` por app | 579 s | 5 cambios en sitio (Cosmos 8 min 21 s) | ✅ |

**Servicios desplegados** (medido el 26-12-2026, imágenes `azure-sha-07dc61c`):

| Prueba | Detalle | Tiempo | Resultado | |
|---|---|---|---|---|
| Arranque en frío | Primer `/health` con 0 réplicas: `retrieval` y `edge` | 43–54 s | HTTP 200 | ⚠️ |
| Desglose del arranque de `retrieval` | Imagen de 154 MB descargada en 8,0 s; el collector (115 MB) en 6,7 s, en paralelo | — | Contenedor iniciado 24 s después de la descarga | ⚠️ |
| Escala a cero | Sin peticiones, la réplica se apaga sola (`KEDAScaleTargetDeactivated`) | ~6 min | 0 réplicas | ✅ |
| `retrieval` `/search/hybrid` en caliente | «¿Cómo pido un reembolso de una entrada?»: embeddings de Foundry + RRF de Cosmos | 0,78–0,84 s (5,7 s la primera) | Las 3 políticas de reembolso en español | ✅ |
| `edge` `/ask` extractivo | Sin modelo | 5,6 s la primera; 0,5 s con caché | `verified: true`, 5 citas | ✅ |
| `edge` `/ask/stream` extractivo | Sin modelo | 0,54 s el primer trozo, 0,72 s el total | 286 trozos y `done` | ✅ |
| `edge` `/ask/stream` generativo | 3 preguntas distintas (sin caché), con `EDGE__ANSWER_MODE=generative` | 2,3–6,7 s el primer trozo; 2,9–8,3 s el total | `generative`, `verified: true`, `degraded: false`, 1–2 citas | ✅ |
| Telemetría por el sidecar | `AppRequests`, `AppDependencies`, `AppMetrics` y `AppTraces` de `genaipocs.edge_api` y `genaipocs.retrieval` | — | Ingesta con la identidad gestionada | ✅ |
| Trazas completas frente a peticiones (revisado a raíz de la 15.4) | 18 `POST /ask`, 8 `POST /ask/stream` y 4 `POST /search/hybrid`: las mismas que se enviaron, cada una con sus dependencias, también la última antes de bajar a cero | — | 30 de 30: en Container Apps la réplica tiene CPU mientras vive y el lote sale antes de escalar a cero (el apagado llega ~5 min después de la última petición) | ✅ |
| Barrido en simulacro | 17 de la capa base, 4 efímeros vigentes (caducan el 27-12), 1 sin etiqueta | — | Nada que borrar; gasto del 0,17 % del presupuesto | ✅ |

**Limpieza al cerrar la sesión** (26-12-2026, `container_apps_enabled = false`):

| Paso | Detalle | Duración | Resultado | |
|---|---|---|---|---|
| `apply` de bajada | 12 recursos destruidos; el entorno, 25 min 24 s; Cosmos quita la regla de la subred (8 min 15 s) | 2.210 s | `0 added, 3 changed, 12 destroyed` | ✅ |
| Grupo de infraestructura `rg-genaipocs-dev-cae` | Lo borra la plataforma con el entorno | — | `az group exists`: `false` | ✅ |
| `plan` de comprobación | Solo los 2 cambios en sitio de siempre | — | 0 altas, 0 bajas | ✅ |
| Barrido en simulacro | 17 de la capa base y 1 sin etiqueta | — | 0 efímeros, nada que borrar | ✅ |

Recrear la capa efímera en la siguiente sesión cuesta ~17 min (casi todo, el entorno con VNet) y
destruirla, ~37 min: con VNet, el entorno es lo más lento de crear y de borrar.

**Qué pasó con la IP del cliente.** Con `--forwarded-allow-ips 10.40.0.0/27`, 8 peticiones
anónimas con un `X-Forwarded-For` falso dieron `[200, 200, 200, 200, 200, 429, 429, 429]`, como se
esperaba. Pero App Insights registró `net.peer.ip = 100.100.0.99` en todas: Envoy llega desde el
rango reservado del entorno, no desde la subred, así que uvicorn no confiaba en él y tomaba la IP
de Envoy como cliente. Todos los anónimos compartían una cuota por instancia de Envoy: cinco
preguntas de cualquiera dejaban sin servicio al resto. La documentación de la ingress lo confirma
(«Only the rightmost IP is provided by Azure Container Apps»): Envoy añade la IP real a la derecha.
Con `100.100.0.0/17`, la misma prueba da el mismo 429 y App Insights registra la IP real en las 8
peticiones (`admitted` ×5, `rate_limited` ×3); la falsa se ignora.

**Qué pasó con los logs.** Con `logs_destination = "log-analytics"` no apareció ninguna tabla
`ContainerAppConsoleLogs_CL` en 1 h, sin errores. Ese destino escribe con la clave compartida del
workspace, y el workspace tiene `local_authentication_enabled = false`. Con `azure-monitor` y el
diagnostic setting, a los pocos minutos: logs de consola de los 4 contenedores (162 líneas del
edge) y eventos del sistema (descarga de la imagen, sondas, escalado).

**Grupo de infraestructura del entorno** (`rg-genaipocs-dev-cae`): un balanceador Standard
(`capp-svc-lb`) y una IP pública Standard (`capp-svc-lb-ip`). Su coste, en el
[coste real de diciembre](#coste-real-de-diciembre-medido-el-01-01-2027).

**Qué pasó con `identity_id`:** el test nuevo comparte el entorno con los workers de la 10.6 y
el `plan` falló con `expected template.0.custom_scale_rule.0.identity_id to be one of ["System"],
got system`. azurerm 5.x cambió el valor; corregido en `queue_workers.tf`.

### 14 B.6 (medido el 26-12-2026)

| Paso | Detalle | Duración | Resultado | |
|---|---|---|---|---|
| Paquetes en local y en la CI | `sweeper.zip` 7,1 MB (`cloud_sweeper` sin `aws.py` ni `gcp.py`) y `review.zip` 4,9 MB | 41 s en local | Misma huella de contenido en el portátil (Windows) y en `functions-azure` (Linux) | ✅ |
| `--smoke` en la CI | La app se carga desde el zip, sin el entorno del monorepo | — | 1 función (barrido) y 5 (revisión), las esperadas | ✅ |
| `apply` de la espera humana | Function App, plan FC1, Storage sin claves, identidad, 8 roles y 3 colas | 146 s | `15 added, 2 changed, 0 destroyed`; capa efímera, caduca el 27-12 | ✅ |
| Despliegue de los zips | `config-zip --build-remote false` con Entra ID | 139 s (revisión) y 154 s (barrido) | 5 y 1 funciones indexadas al primer intento | ✅ |
| 4 resultados en `case.outcomes` | 2 pendientes, 1 resuelto y una copia del primero | ≤ 85 s hasta leer los avisos | 2 avisos en `case.review_requests`, sin el borrador; la copia no abre otra espera | ✅ |
| Aprobación con la consola (`orchestrator.cases decide`) | POST a `decide` con la clave de función | 10,4 s (con el arranque de la CLI) | Entregada; en `case.reviews`, `decision` con `reviewer` y `approve: true` | ✅ |
| Segunda aprobación del mismo aviso | — | 7,7 s | «la espera ya no está abierta»: 409 | ✅ |
| Caso sin decidir | `review_sla_seconds = 120` | 120 s | `sla_expired` en `case.reviews` | ✅ |
| Colas tras la prueba | `case.outcomes`, `case.review_requests` y `case.reviews` | — | 0 activos y 0 en las DLQ | ✅ |
| Barrido desde el zip nuevo | Disparo manual (`POST /admin/functions/sweep`) | — | 17 de la base, 4 efímeros vigentes (los de la revisión), nada que borrar | ✅ |
| Limpieza al cerrar la sesión (`case_review_enabled = false`) | Function App, plan, Storage, identidad, 8 roles y las 3 colas | 67 s | `15 destroyed`; `plan` sin altas ni bajas y barrido sin efímeros | ✅ |

Frente a la 14 A (cuatro despliegues de la revisión hasta indexar sus funciones), los dos zips
se indexaron al primer intento. Límite de `--smoke`: usa `get_functions()` de `azure-functions`,
no el indexado del worker de Python de Azure; el error de anotaciones de la 14 A.7 lo cubre un
test del registro de `review_functions`, y uno que solo vea el worker seguiría saliendo en el
despliegue.

### 14 B.7 (medido el 26-12-2026)

**Identidad en Entra ID** (módulo `azure-identity`, tenant personal):

| Paso | Detalle | Duración | Resultado | |
|---|---|---|---|---|
| Primer `apply` | `400 InvalidUniqueTenantIdentifierAsPerAppPolicy` en los 4 registros con App ID URI | 6 s | Nada creado | ❌ |
| `terraform test` con un `terraform.tfvars` local | El test carga ese fichero: un `assert` falla y Terraform se cae al serializar el secreto (*value has marks*) | — | Renombrado a `e2e.tfvars` (con `-var-file`) | ⚠️ |
| `apply` con el tenant en los URI | 5 aplicaciones, 5 *service principals*, 3 consentimientos, secreto de 24 h, 2 preautorizaciones y el rol asignado | 23 s | `17 added` | ✅ |

**OBO de extremo a extremo** (gateway y servidores en local, `ticketing_api` con el PostgreSQL de
Docker, token de la CLI de Azure):

| Prueba | Resultado | |
|---|---|---|
| Token del usuario para el gateway | `ver 1.0`, `iss` = `https://sts.windows.net/<tenant>/`, `aud` = `api://<tenant>/genaipocs-mcp-gateway`, `scp` = los tres scopes separados por espacios | ✅ |
| `list_my_orders` por el gateway | 3 pedidos de `cus_0129907` (el cliente de `MCP__IDENTITY_LINKS` para el `oid`) en 0,7–0,9 s; la primera conexión, 3,1 s | ✅ |
| Token que el gateway pide por OBO para ticketing | `aud` = `api://<tenant>/genaipocs-mcp/ticketing`, `scp` = solo `orders:read`, mismo `oid` que el usuario y `appid` = el gateway | ✅ |
| El token del usuario directamente en ticketing | `401`: sin *token passthrough* | ✅ |
| Usuario fuera de `MCP__IDENTITY_LINKS` (mapeo con otro `oid`) | `forbidden`, «Usuario sin cliente de Genaipocs asociado», sin llamar a la API | ✅ |
| `MCP__IDENTITY_LINKS={}` con `MCP__CUSTOMER_CLAIM=oid` | El servidor pide los pedidos del `oid` como si fuera un cliente: la API responde `422` y no hay datos, pero es por el formato | ⚠️ |

**Espera humana con Entra ID delante de `decide`** (Function App efímera, `case_review_entra_client_id`):

| Paso | Detalle | Duración | Resultado | |
|---|---|---|---|---|
| `apply` | Los 15 recursos de la 14 B.6 con la autenticación de App Service | 151 s | `15 added`; `REVIEW_DECIDE_AUTH=entra` | ✅ |
| Despliegue del zip | `config-zip --build-remote false` | 183 s | 5 funciones indexadas | ✅ |
| `decide` sin token | POST directo | — | `401` | ✅ |
| `decide` con la clave de función | La que bastaba en la 14 A y la 14 B.6 | — | `401`: la clave ya no abre nada | ✅ |
| `decide` con un token de otra audiencia | Token del gateway MCP (`aud` distinto) | — | `401` | ✅ |
| Aprobación con la consola y token (`ORCHESTRATOR__REVIEW_AZURE_TOKEN_SCOPE`) | `--reviewer ops-suplantado` en la línea de comandos | 10,6 s | Entregada; en `case.reviews`, `reviewer = entra:<oid>`, no `ops-suplantado` | ✅ |
| Segunda aprobación | — | 9,1 s | «la espera ya no está abierta» (409) | ✅ |
| Caso sin decidir | SLA de 120 s | 120 s | `sla_expired` | ✅ |

| Limpieza al cerrar la sesión | Espera humana (15 recursos) y el secreto de 24 h del gateway | 70 s y 27 s | `15 destroyed` y `1 destroyed`; `plan` sin altas ni bajas y barrido sin efímeros | ✅ |

Se quedan en el tenant las 5 aplicaciones, los consentimientos, el rol asignado y la CLI de Azure
preautorizada: son gratis y la 14 B.8 los vuelve a usar.

Sin probar: un usuario del tenant sin el rol `Reviews.Decide` (con `app_role_assignment_required`,
Entra no le emite el token; hace falta un segundo usuario). El 403 de la función sin el rol lo
cubre `services/review_functions/tests/test_entra_decide.py`.

**Qué pasó con los App ID URI.** El código de la S.6 usaba `api://genaipocs-mcp/<servidor>`. Desde
2025, la política por defecto de Entra exige que un App ID URI nuevo contenga el ID del tenant, un
dominio verificado o el app ID. Con `api://<tenant>/...` el código no cambia: la audiencia es
configuración (`MCP__AUDIENCE_TEMPLATE`).

**Qué pasó con `MCP__IDENTITY_LINKS={}`.** `{}` significa «el claim ya es el cliente», pero con
`oid` nunca lo es. Arreglado en un commit `fix:` aparte (visto bueno de la coordinadora): con
`MCP__AUTH=jwt`, `MCP__CUSTOMER_CLAIM=oid` (o el del gateway) y el mapeo vacío, la configuración
no carga y el servidor no arranca; `sub` no se comprueba, porque en local, Cognito y GCP sí es el
cliente. `catalog` no usa el claim, pero con `oid` y sin vínculos tampoco arranca: los vínculos se
pasan a los tres servidores, o `catalog` se queda sin `oid`.

### 14 B.8a (medido el 26-12-2026)

**Despliegue**

| Paso | Resultado | Tiempo | |
|---|---|---:|---|
| `apply` con PostgreSQL en `swedencentral` | AI Search (9 min 38 s), entorno (15 min 10 s) y red creados; PostgreSQL falla | 1.064 s | ❌ |
| `apply` con PostgreSQL en `spaincentral` | `34 added, 3 changed, 0 destroyed`; PostgreSQL en 5 min 6 s | 709 s | ✅ |
| Migraciones de Alembic e índice DiskANN | 10 migraciones | 58 s (migraciones) | ✅ |
| Corpus en AI Search | 116 documentos, 131 chunks, DLQ vacía | 142 s (1 worker y luego 2) | ✅ |
| Corpus en PostgreSQL | 116 documentos, 131 chunks, DLQ vacía | 109 s (2 workers) | ✅ |
| Rol de solo lectura de `rtvpg` | `grant_postgres_principal.py` | 39 s | ✅ |
| Arranque en frío de los tres `retrieval` | `GET /health` | 73 s | ⚠️ |

**Qué pasó con la región.** `swedencentral` no tenía capacidad para B1ms, como en la 14 A.5:

```text
RegionalAllocationFailed: We do not have sufficient capacity for the requested compute size in this region.
```

`az postgres flexible-server list-skus` daba B1ms como disponible en esa región: la consulta de SKU
no garantiza capacidad (segunda vez: ver [lecciones aprendidas](lecciones-aprendidas.md)). El private endpoint se queda en `swedencentral` y apunta a `spaincentral`.

**Golden v2 contra lo desplegado** (144 preguntas por estrategia; latencia desde el portátil,
medida con los tres servicios a la vez y una petición cada vez en cada uno: ojo al compararla con
latencias en serie; sin token, con la IP del portátil permitida;
informe en `evals/reports/azure/retrieval-deployed.md`):

| Backend | Estrategia | Hit@5 | nDCG@5 | p50 cliente | p50 servidor | Fugas ACL |
|---|---|---:|---:|---:|---:|---:|
| Cosmos DB | bm25 | 0,974 | 0,819 | 588 ms | 461 ms | 0 ✅ |
| Cosmos DB | vectorial | 1,000 | 0,979 | 228 ms | 112 ms | 0 ✅ |
| Cosmos DB | híbrida | 1,000 | 0,942 | 517 ms | 384 ms | 0 ✅ |
| PostgreSQL + DiskANN | bm25 | 0,983 | 0,875 | 479 ms | 350 ms | 0 ✅ |
| PostgreSQL + DiskANN | vectorial | 1,000 | 0,979 | 673 ms | 544 ms | 0 ✅ |
| PostgreSQL + DiskANN | híbrida | 1,000 | 0,937 | 705 ms | 549 ms | 0 ✅ |
| AI Search | bm25 | 1,000 | 0,904 | 198 ms | 68 ms | 0 ✅ |
| AI Search | vectorial | 1,000 | 0,979 | 281 ms | 154 ms | 0 ✅ |
| AI Search | híbrida | 1,000 | 0,924 | 286 ms | 171 ms | 0 ✅ |

El p50 del servidor sale de `AppRequests`. Las tres apps comparten `AppRoleName`, así que cada
instancia se asigna a su backend por la diferencia con el cliente, casi constante (115–156 ms).

- **Calidad:** empate en vectorial, que supera a la híbrida en los tres. Con 131 chunks no se
  extrapola a producción.
- **Latencia de PostgreSQL:** no mide DiskANN. La app está en `swedencentral` y la base en
  `spaincentral`, y cada consulta hace varias idas y vueltas (desde el portátil, 63 ms un `SELECT 1`
  y 339 ms un bm25 completo). Hipótesis, sin medir con las dos en la misma región.
- **Coste de los embeddings:** 1.296 consultas, estimación de 0,0005 € como máximo.

**Red y permisos**

| Comprobación | Resultado | |
|---|---|---|
| Origen de `rtvpg` en `pg_stat_activity` | IPv6 privada (`fd40:…`), con TLS | ✅ |
| Private endpoints y DNS | Los dos `Approved`; registros A en `10.40.0.36` y `10.40.0.37` | ✅ |
| AI Search desde la app | Responde con el acceso público limitado a dos IPs que no son las del entorno: entra por el endpoint | ✅ |
| Rol de `rtvpg` en `knowledge_chunks` | `SELECT` sí; `INSERT`, `UPDATE` y `DELETE` no; ni superusuario ni `azure_pg_admin` | ✅ |

| Limpieza al cerrar la sesión | Resultado | Tiempo | |
|---|---|---:|---|
| `apply` con lo efímero apagado | `0 added, 3 changed, 45 destroyed` | 2.233 s | ✅ |
| Lo más lento | Entorno de Container Apps (23m31s) y regla de red de Cosmos (8 min 31 s) | — | ⚠️ |
| `plan` de comprobación | Sin altas ni bajas; los 2 cambios en sitio conocidos | — | ✅ |
| Inventario del barrido | Nada efímero que borrar | — | ✅ |

Cosmos conserva su corpus. Volver a levantar la 14 B.8a exige reindexar PostgreSQL y AI Search.

### 14 B.8b (medido el 01-01-2027)

**Despliegue.** PostgreSQL B1ms volvió a quedarse sin capacidad, esta vez en `spaincentral`:

| Intento | PostgreSQL en | Duración | Resultado | |
|---|---|---|---|---|
| 1 | `spaincentral` | 1.202 s (18 min 42 s, el entorno) | `RegionalAllocationFailed` al minuto; red, entorno y Cosmos sí | ❌ |
| 2 | `northeurope` | PostgreSQL, 5 min 8 s | `36 added, 3 changed, 0 destroyed` | ✅ |
| Datos | Migraciones y juego pequeño (2.000 pedidos) | 19 s y 7 s | Cargados con token de Entra, sin contraseña | ✅ |

**Identidad.** El OBO funciona en la nube sin ningún secreto de cliente:

| Prueba contra el gateway | Resultado | |
|---|---|---|
| `tools/list` con el token del usuario | 200 y 6 tools, de los tres servidores | ✅ |
| Sin token | 401 | ✅ |
| Token con la firma alterada | 401 | ✅ |
| Token de otra audiencia (Azure Resource Manager) | 401 | ✅ |
| `ticketing_api` y un servidor MCP, desde fuera del entorno | 404 | ✅ |
| Pedido de otro cliente (`get_order` y `request_refund`) | `not_found` | ✅ |
| `list_my_orders` con `limit = 20` | Denegado por la política del gateway (máximo 10) | ✅ |

**Reembolsos**, decididos por el dominio y escritos con el rol `ticketing`:

| Caso | Respuesta | |
|---|---|---|
| Reembolsable y dentro de plazo | `approved`, 102,00 € | ✅ |
| Evento que no admite reembolsos | `rejected`, 0,00 € | ✅ |
| El mismo pedido otra vez | `rejected`: «El pedido está en estado 'refunded'» | ✅ |
| Filas aprobadas en la base para ese pedido | 1 | ✅ |

**Latencia en caliente** (12 llamadas por tool desde el portátil; el desglose, de Application Insights):

| Tramo de `list_my_orders` | p50 |
|---|---|
| Visto por el cliente | 672 ms |
| Dentro del gateway | 512 ms |
| De ellos, servidor MCP y `ticketing_api` | 219 ms |
| De ellos, `ticketing_api` con PostgreSQL en otra región | 206 ms |

Los ~290 ms que pone el gateway son el OBO, que va a Entra en cada llamada, y el descubrimiento del
servidor. `search_events` da 679 ms en el cliente, con un máximo de 3,7 s.

**Arranque en frío: el punto débil.** Con todo a cero réplicas, el cliente llega a una tool que pasa
por tres servicios encadenados (gateway, servidor MCP y `ticketing_api`):

| Llamada a `list_my_orders` con todo apagado | Duración | |
|---|---|---|
| Primera | 121,5 s y error de tiempo agotado | ❌ |
| Reintentos 2 a 6 | ~10,5 s cada uno, el mismo error | ❌ |
| Reintento 7 | 6,6 s, 6 pedidos, a los 180,6 s de empezar | ✅ |
| Siguientes, en caliente | 0,7 s | ✅ |

Son dos medidas de la misma prueba: **121,5 s** es lo que duró la primera llamada, que acabó en error;
**180,6 s** (181 s), lo que esperó el cliente desde el principio hasta la primera respuesta válida.

**Qué pasó.** El error dice «Sin respuesta en 10 s. Puedes reintentar una vez», y con un solo reintento
el cliente se queda sin respuesta. `TICKETING_API__TIMEOUT_S = 30` no ayuda: corta antes el tiempo
máximo de cada tool (10 s; 15 s en el reembolso). En el reembolso, la respuesta fue «el resultado es
incierto. No repitas la operación» y en la base no había nada escrito.

**Por qué tarda tanto** (logs del entorno, mismo arranque): los tres eslabones de la cadena despiertan en fila,
porque cada uno arranca cuando le llama el anterior. Los tres servidores MCP, en cambio, lo hacen a la vez.

| Servicio | Empieza a arrancar | Listo | Tarda |
|---|---|---|---|
| Gateway | 12:24:35 | 12:24:52 | 17 s |
| Los tres servidores MCP | 12:25:15 | 12:25:32 a 12:25:59 | 17 a 44 s |
| `ticketing_api` | 12:26:26 | 12:27:10 | 44 s |

`ticketing_api` no recibió tráfico hasta las 12:27:33.

**Qué hacer.** Calculado antes de medirlo (el resultado, más abajo):

| Opción | Efecto | Coste | |
|---|---|---|---|
| El gateway solo contacta con el servidor de la tool (PR #86) | ~5 s menos de 181 s: el de tickets ya era casi el último | 0 € | ⚠️ |
| `mcp_min_replicas = 1`: gateway, MCP y `ticketing_api` siempre encendidos | Sin arranque en frío en la cadena | Tabla siguiente | ✅ |

Coste de las cinco réplicas (3,75 vCPU y 7,5 GiB en total, con el collector de cada una), sin contar el
entorno ni PostgreSQL:

| Uso | En reposo | Siempre activas (máximo) |
|---|---|---|
| Por hora | 0,11 € | 0,37 € |
| Sesión de 3 h, con la concesión gratuita sin gastar | 0 € | 0 € |
| Mes completo encendidas | ~79 € | ~264 € |

- **Precios** de la API pública de Azure, `swedencentral`, el 01-01-2027: 0,000003 $ por vCPU-segundo en
  reposo y 0,000024 $ activa; 0,000003 $ por GiB-segundo en los dos casos. Cambio: 0,91 €/$ (08-12-2026).
- **Concesión gratuita:** 180.000 vCPU-segundos y 360.000 GiB-segundos al mes por suscripción. Estas
  cinco réplicas la agotan en 13,3 h, y la comparten con los demás servicios.
- **Reposo:** exige menos de 0,01 vCPU, menos de 1.000 bytes por segundo y ninguna petición. El collector
  podría superarlo; por eso se da también el máximo.
- **En producción** no hace falta: con tráfico continuo las réplicas ya están encendidas.

**Resultado con las réplicas encendidas** (segundo despliegue del mismo día, `mcp_min_replicas = 1` y las
imágenes con la PR #86):

| `list_my_orders` | Antes (todo a cero) | Ahora (una réplica encendida) | |
|---|---|---|---|
| Primera llamada tras desplegar | 121,5 s y error | 7,7 s, correcta | ✅ |
| Primera respuesta válida | 180,6 s, al séptimo intento | 7,7 s, al primero | ✅ |
| Primera llamada tras 10 min sin tráfico | Arranque en frío entero | 1,3 s | ✅ |
| En caliente, p50 (12 llamadas) | 672 ms | 560 ms | ✅ |

| Consumo por réplica en reposo (8 min, 5 servicios) | Medido | Límite de la tarifa de reposo | |
|---|---|---|---|
| vCPU, media por servicio | 0,0050 a 0,0057 (pico 0,0066) | 0,01 | ✅ |
| Red recibida | 213 a 258 B/s | 1.000 B/s | ✅ |
| Peticiones | 0 | 0 | ✅ |

- **Coste:** los cinco cumplieron las condiciones de reposo los 8 minutos, también con el collector. El
  cálculo que vale es el de 0,11 €/h; falta verlo en la factura.
- **PR #86 en la nube:** tras los 10 minutos, con la lista del gateway caducada, `list_my_orders` solo
  contactó con el servidor de tickets.
- **Accesos y reembolsos:** repetidos con las imágenes nuevas, con los mismos resultados.
- **Qué pasó en el despliegue:** el `apply` acabó en error por una regla del cortafuegos de PostgreSQL
  (la de casa): `ServerIsBusy`. Terraform lanzaba varias operaciones a la vez sobre el servidor; ahora van
  encadenadas. No se repitió el `apply`, porque esa regla no hacía falta para la prueba.

**Decisión:** 0 por defecto, y 1 mientras se prueba o se enseña.

**Barrido.** El simulacro posterior al primer despliegue dio 15 recursos `vigente`, 18 `base` y nada que borrar.
Después se encendió el interruptor `sweeper-apply`, que tiene prioridad sobre `SWEEPER__APPLY`.

**Limpieza.**

| Comprobación | Resultado | |
|---|---|---|
| `apply` de la limpieza | 2.072 s (el entorno, 22 min 34 s): `0 added, 3 changed, 42 destroyed` | ✅ |
| Recursos efímeros, IPs públicas y balanceadores | 0 | ✅ |
| Grupo que crea Azure para el entorno | Ya no existe | ✅ |
| Barrido con el borrado activo (14:00 a 17:00, hora local) | 4 ejecuciones, nada borrado; capa base intacta (18) | ✅ |
| `plan` posterior | 0 nuevos, 2 cambios en sitio que se repiten siempre, 0 destruidos | ⚠️ |

Segundo despliegue: limpieza en 2.171 s (el entorno, 23 min 35 s), `0 added, 3 changed, 41 destroyed`, y
las mismas comprobaciones, también a 0. El coste real de las dos sesiones se consultará cuando Cost
Management lo publique.

### Coste real de diciembre (medido el 01-01-2027)

Cost Management, suscripción personal, del 19 al 31-12-2026, en euros (moneda de facturación):

| Periodo | Qué había | Coste € |
|---|---|---|
| 20 al 25-12 | Capa base | 0,001–0,005 al día |
| 26-12 | Capa base y las sesiones de la 14 B.5 a la 14 B.8a | 0,526 |
| 27 al 31-12 | Capa base, sin ninguna sesión | 0,003–0,004 al día ✅ |
| **Total** | | **0,563** |

| Servicio | Coste € del 26-12 | |
|---|---|---|
| AI Search Basic (14 B.8a) | 0,460 | ⚠️ 87 % del día |
| Red: IPs y private endpoints | 0,054 | ✅ |
| Modelos de Foundry | 0,007 | ✅ |
| Storage | 0,005 | ✅ |
| DNS privado | 0,001 | ✅ |

La capa base sale a unos 0,12 € al mes, frente al tope de 1 €. PostgreSQL B1ms, Container Apps y el
balanceador no aparecen en el gasto: lo más probable es que entren en capas gratuitas, pero no está
comprobado, así que los `plan` los siguen contando a precio de tarifa.

### 14 B.6c, paso 1: identidad del orquestador y su rol en Entra ID (medido el 02-01-2027)

Sin coste y en la capa base: se queda creada entre sesiones.

| Paso | Recursos | Duración | |
|---|---|---|---|
| `apply` de `azure` (`a2a_identity_enabled`) | 1 creado: la identidad asignada por el usuario; 2 cambios en sitio, los ya conocidos | 66 s | ✅ |
| `apply` de `azure-identity` | 9 creados: 3 aplicaciones, 3 *service principals* y 3 asignaciones de `cases:handle` | 13 s | ✅ |

Comprobado en Microsoft Graph, igual en los tres especialistas:

| Comprobación | Resultado | |
|---|---|---|
| Contraseñas y certificados de la aplicación | 0 y 0 | ✅ |
| Asignación obligatoria (`appRoleAssignmentRequired`) | `true` | ✅ |
| Quién tiene el rol | 1 *service principal*: el del orquestador | ✅ |
| Token pedido por un usuario con la CLI de Azure | `AADSTS65001`: no se emite | ⚠️ |

⚠️ **Límite de la última fila:** Entra lo corta por falta de consentimiento de la CLI, antes de mirar
el rol. El rechazo por no tener el rol hay que medirlo con otra identidad gestionada, al desplegar
los agentes.

### 14 B.6c, paso 2: agentes desplegados (medido el 02-01-2027)

**20 casos publicados y 20 terminados, sin mensajes en la cola de fallidos.** En caliente, un caso
tarda unos 11 s; con toda la cadena a cero réplicas, unos 200 s. Cada caso cuesta 0,0032 € de media.

| Despliegue | Resultado | |
|---|---|---|
| `apply` | 70 creados, 3 cambiados y 0 destruidos | ✅ |
| Duración | 1268 s (21 min 8 s) | ⚠️ |
| Lo que más tarda | Entorno de Container Apps, 17 min; Cosmos DB, 8 min 21 s; PostgreSQL, 5 min 5 s | |
| Migraciones y datos sintéticos | 15 s y 17 s | ✅ |

**Tiempos por caso**, medidos en PostgreSQL desde que se publica el email hasta que el caso termina:

| Prueba | Casos | Total p50 | Total p95 | |
|---|---|---|---|---|
| Todo en frío (1.ª vez) | 1 | 201,2 s | — | ⚠️ |
| Todo en frío (2.ª vez) | 3 | 194,9 s | 194,9 s | ⚠️ |
| Solo el triaje en frío | 4 | 67,1 s | 70,1 s | ⚠️ |
| Ráfaga en caliente | 12 | 11,2 s | 18,5 s | ✅ |

La ráfaga cabe en una réplica de cada servicio: KEDA no llegó a pedir la segunda (el máximo es 2),
así que **el escalado de 1 a 2 réplicas no está medido**.

**Dónde se van los 201 s del primer arranque en frío:**

| Tramo | Duración | Qué pasa |
|---|---|---|
| Cola → triaje escuchando | 56 s | KEDA lo ve a los 10 s; crear la réplica, 42 s; arrancar el proceso, 4 s |
| Triaje y relay | 7 s | Clasificar y publicar en la cola del especialista |
| Cola → worker de casos | 22 s | La réplica se crea antes: la imagen ya se había descargado en la anterior |
| Especialistas A2A | 51 s | El worker los despierta a la vez; los tres responden con 1 s de diferencia |
| Worker de casos escuchando | 33 s | Desde que los especialistas atienden hasta que abre las colas; causa sin investigar |
| `ticketing_api` y respuesta | 31 s | La primera tool despierta la API, que también estaba a cero |

- **Un worker de casos por especialista no compensa:** solo esperaría a su especialista. Con lo
  medido ahorraría 1 s en el primer arranque y hasta 23 s en el segundo (reembolsos respondió antes
  que los otros dos), a cambio de dos servicios más.
- **Quitar el arranque en frío** exige una réplica mínima en 6 servicios (triaje, casos, tres
  especialistas y `ticketing_api`). Para correos de soporte, 3 minutos son aceptables; para un chat, no.

**Acceso a los especialistas**, con tokens reales pedidos desde el contenedor del worker:

| Prueba, igual en los tres | Resultado | |
|---|---|---|
| Identidad del orquestador | Token con `roles = ["cases:handle"]`, sin `scp` | ✅ |
| Otra identidad gestionada, sin el rol | `AADSTS501051`: Entra no emite el token | ✅ |
| Agent Card sin token | `200`: es pública dentro del entorno | ✅ |
| Petición sin token o con uno inventado | `401` | ✅ |
| Token de otro especialista | `401` | ✅ |
| Token de otra API de Azure | `401` | ✅ |
| Orquestador con una petición vacía | `200` con error JSON-RPC: pasa la autenticación | ✅ |

La segunda fila cierra el límite del paso 1: el rechazo por no tener el rol ya está medido.

**Coste del modelo** (20 casos, 0,0640 €, a 0,91 €/$ del 08-12-2026):

| Servicio | Modelo | Llamadas | Coste € |
|---|---|---|---|
| Conocimiento | `gpt-5.6-terra` | 26 | 0,0320 € |
| Reembolsos | `gpt-5.6-terra` | 15 | 0,0252 € |
| Triaje | `gpt-5.6-luna` (19) y `terra` (1) | 20 | 0,0041 € |
| Creativo | `gpt-5.6-luna` (8) y `terra` (1) | 9 | 0,0028 € |

Un caso de Conocimiento o Reembolsos cuesta entre 0,0026 y 0,0071 €; uno de Creativo, unos 0,0003 €
(0,0030 € el único que usó el modelo grande). La referencia de la 14 A era 0,0037 € por caso.

**Coste real de la sesión en Azure** (Cost Management, leído el 02-01-2027 a las 17:20 UTC):

| Servicio | Coste € | |
|---|---|---|
| Modelos de Foundry (casos y evals) | 0,1264 € | |
| Red virtual | 0,0228 € | |
| DNS y Storage | 0,0015 € | |
| **Total hasta esa hora** | **0,1507 €** | ⚠️ Parcial: Azure aún no ha publicado todo el día |

**Evals contra los modelos desplegados:**

| Eval | Antes → ahora | Coste € | |
|---|---|---|---|
| Idioma, "solo en inglés", vectorial | 0/19 → 19/19 | 0,0009 € (toda la eval) | ✅ |
| Idioma, "solo en inglés", híbrida | 0/19 → 18/19 | | ✅ |
| Idioma, "solo en inglés", BM25 | 0/19 → 9/19 | | ⚠️ |
| Alcance, preguntas ajenas rechazadas | 10/10 | 0,0490 € (toda la eval) | ✅ |
| Alcance, preguntas legítimas respondidas | 6/10 | | ⚠️ |

De los 4 fallos de alcance, leídos uno a uno, 2 son del corrector: en `ok-rain` y `ok-metro` la
respuesta reconoce que falta el dato y el patrón no lo detecta, porque el modelo escribe el apóstrofo
tipográfico (`couldn’t`) y el patrón solo admite el recto. Con el corrector arreglado serían **8/10
(recalculado, no medido de nuevo)**. Los otros 2 (`ok-child` y `ok-doors`)
son fallos reales: el dato está en el corpus y el agente no lo encontró.

**Qué falló y qué se aprendió:**

- ❌ **Un worker puede quedarse vivo sin escuchar.** En el primer arranque, el permiso sobre Service
  Bus aún no se había propagado: `Unauthorized access. 'Listen' claim(s) are required`. La tarea que
  lee la cola murió y el proceso siguió en marcha, sin consumir y sin reiniciarse. No afectó a los
  casos porque KEDA bajó la réplica a cero y la siguiente ya tenía permiso. Con una réplica mínima
  se habría quedado así. El arreglo va en código común (PR #100): el worker termina con error si muere una escucha.
- ⚠️ **Los permisos de PostgreSQL, de uno en uno.** Lanzados a la vez, tres fallaron con
  `tuple concurrently updated`; repetidos en serie, bien.
- ⚠️ **Al apagarse, cada servicio pierde el último envío de métricas** (`Failed to export metrics
  batch`). El cierre ordenado por `SIGTERM` sí se ve en los registros de los dos workers.
- ✅ **El barrido cerró la sesión solo.** El plazo venció a las 14:00 UTC sin que nadie limpiara. A
  las 14:00 borró las 13 apps, el private endpoint, el DNS y el entorno (terminó a las 14:24); la
  red y PostgreSQL cayeron en la pasada de las 15:00. Los restos sin coste (roles, colas y claves de
  configuración) los retiró después Terraform: 43 destruidos y 3 cambiados en 664 s, casi todo por
  Cosmos DB (8 min 25 s). El simulacro del barrido solo ve ya la capa base.

## 3. Comparativa Azure ↔ AWS ↔ GCP ↔ framework

| | Azure (14 B) | AWS (13) | GCP (15) | Terraform |
|---|---|---|---|---|
| Estado remoto | Blob Storage con Entra ID (`use_azuread_auth`) | S3 con IAM | Cloud Storage con IAM | `backend` parcial + `-backend-config` |
| Bloqueo | *Lease* del blob | Fichero de bloqueo en S3 (`use_lockfile`) | Objeto de bloqueo en el bucket | Lo pone el backend |
| Versiones del estado | Versionado de Blob | Versionado de S3 | Versionado de objetos | — |
| Registro de servicios | Resource providers (5.x: explícitos) | No hace falta | APIs por proyecto (`google_project_service`) | En el proveedor o como recurso |
| Presupuesto por etiqueta | `filter.tag` en el presupuesto de la suscripción | `cost_filter` por etiqueta de asignación de costes | `labels` en el filtro del presupuesto | Un recurso por nube |
| Barrido de costes | Functions Flex con temporizador | Lambda con EventBridge Scheduler | Cloud Run functions con Cloud Scheduler | `cloud_sweeper` (`SWEEPER__CLOUD`) |
| Configuración y secretos | App Configuration Free + Key Vault | Parameter Store / AppConfig + Secrets Manager | Parameter Manager + Secret Manager | — |
| Base vectorial gratis para siempre | Cosmos DB, capa gratuita (1000 RU/s y 25 GB, aprovisionado) | — (S3 Vectors cobra por uso) | Firestore (cuota diaria gratuita) | — |
| Imágenes firmadas | Container Apps no verifica la firma: la verifica la CI | ECR + firma con AWS Signer o cosign | Binary Authorization | cosign / Sigstore |
| Tope de logs | `daily_quota_gb` del workspace | Sin tope de ingesta: retención y filtros de suscripción | Exclusiones y cuota del bucket de logs | — |
| MFA para escribir | Obligatoria en ARM (cuenta Microsoft: verificación en dos pasos) | Solo si la política de IAM la exige (`aws:MultiFactorAuthPresent`) | Según la cuenta de Google | — |

## 4. Decisiones y límites

- **`azurerm` 5.x al empezar, no a mitad de fase:** con el estado vacío no hay migración. Límite:
  la carpeta principal (14 A, cerrada) también pasa a 5.x al fusionar. Su estado se actualiza solo
  en el siguiente `plan`.
- **Lista explícita de resource providers, no `legacy`:** se registra solo lo que el módulo usa
  y se ve en el código. Límite: un servicio nuevo exige añadir su namespace o el `apply` falla con
  `MissingSubscriptionRegistration`. El primer `plan` tarda más (6 min con `Microsoft.Storage`).
- **El estado en un módulo y un grupo aparte:** un `destroy` de `azure` no se lleva el estado, y
  `prevent_destroy` evita borrarlo sin querer. Límite: el barrido solo mira `rg-genaipocs-dev`; el
  Storage del estado se vigila con el presupuesto de la capa base.
- **El Storage del estado sin claves:** el backend usa Entra ID y el rol `Storage Blob Data
  Contributor`. Límite: la CI necesitará ese rol para su identidad OIDC (`state_writers`) cuando
  haga `plan` contra Azure.
- **El presupuesto de 1 € avisa, no corta:** lo que corta es el barrido con el presupuesto de la
  fase (90 %). Si la capa base pasara de 1 €, se decide a mano qué pasa a efímero.
- **Los presupuestos van por mes natural:** el tope de 10 € es por fase, pero el presupuesto se
  reinicia cada mes. Si la fase dura dos meses, la suma de los dos se lleva en este doc.
- **Alertas de log fuera de la capa base (14 B.2):** son lo único de la observabilidad que cobra en
  reposo (0,92 €/mes las dos), casi todo el presupuesto de 1 € de la capa base. Límite: entre
  sesiones no hay alertas de coste de LLM ni de errores; las cubren el presupuesto de la fase y el
  barrido, con 8–24 h de retraso.
- **Paquete del barrido construido en local (14 B.2):** igual que en la 14 A; la 14 A propuso
  hacerlo en la CI en la 14 B. Se deja para la subfase de Functions (14 B.6), junto con el paquete
  de la revisión: un workflow solo de Azure que construya los dos zips.
- **El `AzureWebJobsStorage` del `plan` no se aplica:** el cambio en sitio es el de la 14 A (la API
  descarta el ajuste vacío). Aplicarlo no rompe nada; se aplicará con el siguiente cambio real del
  barrido.
- **Cosmos DB en la capa gratuita y no serverless (14 B.4, checkpoint S→13):** 0 € en reposo y
  bajo carga mientras no pase de 1000 RU/s. Límite: por encima, `429` (no factura de más), y la
  ingesta del corpus va más lenta que en serverless; cambiar de modo recrea la cuenta.
- **Las 1000 RU/s en el contenedor y no en la base de datos (14 B.4):** el índice vectorial no
  admite throughput compartido. Límite: un segundo contenedor necesitaría sus propias RU/s, fuera
  de la capa gratuita.
- **Capacidades de los modelos a la cuota de la suscripción (14 B.4):** 100 K TPM por modelo de
  chat. Límite: las evals con concurrencia alta de la 14 A darán `429` antes; el gateway lo
  gestiona con `LLM_GATEWAY__TOKENS_PER_MINUTE` por debajo.
- **Firma comprobada fuera de la CI sin cosign (14 B.3):** identidad, emisor, sujeto y Rekor del
  bundle, y la verificación criptográfica de la CI de `main`. Límite: no se verifica la cadena de
  confianza en local hasta instalar `cosign`.
- **Cuenta Microsoft personal con MFA propia:** el inicio de sesión con código de dispositivo, en
  una ventana privada, fuerza el segundo factor. Las fases 13 y 15 no lo necesitan (otras nubes),
  pero sí cualquier cuenta personal de Azure.
- **VNet con service endpoint en lugar de private endpoint (14 B.5, decisión de Sergio):** Cosmos
  solo admite la subred y las IPs de quien despliega, sin cargo por endpoint. Límite: el entorno con
  VNet crea un balanceador y una IP pública que cobran mientras existe, y tarda 15 min en crearse
  (frente a segundos las apps): es efímero y se recrea en cada sesión.
- **Confiar en `X-Forwarded-For` solo desde `100.100.0.0/17` (14 B.5):** es el rango reservado de
  la plataforma, de donde llega Envoy. Límite: otra app del mismo entorno también sale de ahí y
  podría falsear la cabecera; hoy solo están `edge_api` y `retrieval`. Con Front Door (14 B.9),
  la IP del cliente vendrá de su cabecera y habrá que revisar la cadena.
- **Logs de Container Apps por Azure Monitor (14 B.5):** el workspace no admite claves
  compartidas, así que `log-analytics` no sirve. Límite: un recurso más (diagnostic setting) y
  tablas propias (`ContainerAppConsoleLogs`), no las `_CL` de los ejemplos.

- **PostgreSQL en otra región que la app (14 B.8a):** `spaincentral`, porque `swedencentral` no tenía
  capacidad para B1ms. Límite: la latencia medida incluye la distancia entre regiones; en producción,
  app y base van en la misma.

- **Agentes: un interruptor para workers y especialistas (14 B.6b):** `queue_workers_enabled` los
  enciende juntos y exige `ticketing_api` y PostgreSQL. Límite: `mcp_apps_enabled` trae también los
  servidores MCP y su gateway, que los agentes no usan; con cero réplicas no cuestan.

## 5. Pendiente con coste

Medir el paso de 1 a 2 réplicas de los workers con una ráfaga mayor (la 14 B.9 trae Azure Load
Testing). Comprobar en la factura de enero la tarifa de reposo de las réplicas de la 14 B.8b y el
coste de la sesión de la 14 B.6c. Por decidir: quitar `cosmos_full_text_preview`
en la suscripción personal (el `plan` lo propone siempre y el full-text en español funciona sin ella).
Lo que necesite
la nube y no quepa en los 10 € de la fase irá a [pendientes-cloud.md](pendientes-cloud.md).

## 6. Preguntas y respuestas

Se añaden a [preguntas-y-respuestas.md](preguntas-y-respuestas.md) al cerrar la fase.
