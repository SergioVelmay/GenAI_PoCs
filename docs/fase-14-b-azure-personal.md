# Fase 14 B · Despliegue espejo en Azure (suscripción personal)

**Objetivo:** el mismo sistema que se probó en la [14 A](fase-14-a-azure-creditos.md), desplegado
en la suscripción personal de pago por uso. Lo que cuesta céntimos se queda entre sesiones (**1 €
por periodo**) y lo caro se crea y se destruye en la misma sesión (**10 € por fase**), con el
alcance del [checkpoint S→13](fase-13-s-checkpoint.md). Rama `fase/14-b`, en su propio worktree.

| Subfase | Commit | Qué |
|---|---|---|
| 14 B.1 | (este commit) | `azurerm` 5.x, estado remoto en Blob Storage, capa base con dos presupuestos (1 € de la capa base y 10 € de la fase) y MFA obligatoria en la suscripción |

## Arquitectura

```mermaid
flowchart LR
  Dev["Portátil (az login con MFA)"] -->|"terraform init -backend-config"| ST["Estado remoto (azure-state)"]
  Dev -->|"plan y apply"| RG["Grupo del proyecto"]
  ST -.->|"un blob por módulo y workspace"| RG
  RG --> B10["Presupuesto de la fase"]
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
| Variables de la 14 B (suscripción, correo, instancia `002`, flags) | `infra/terraform/azure/terraform.tfvars` y `infra/terraform/azure-state/terraform.tfvars` (ignorados por Git) |
| Tests simulados | `infra/terraform/azure-state/tests/state.tftest.hcl` e `infra/terraform/azure/tests/workspace.tftest.hcl` |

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

## 3. Comparativa Azure ↔ AWS ↔ GCP ↔ framework

| | Azure (14 B) | AWS (13) | GCP (15) | Terraform |
|---|---|---|---|---|
| Estado remoto | Blob Storage con Entra ID (`use_azuread_auth`) | S3 con IAM | Cloud Storage con IAM | `backend` parcial + `-backend-config` |
| Bloqueo | *Lease* del blob | Fichero de bloqueo en S3 (`use_lockfile`) | Objeto de bloqueo en el bucket | Lo pone el backend |
| Versiones del estado | Versionado de Blob | Versionado de S3 | Versionado de objetos | — |
| Registro de servicios | Resource providers (5.x: explícitos) | No hace falta | APIs por proyecto (`google_project_service`) | En el proveedor o como recurso |
| Presupuesto por etiqueta | `filter.tag` en el presupuesto de la suscripción | `cost_filter` por etiqueta de asignación de costes | `labels` en el filtro del presupuesto | Un recurso por nube |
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
- **Cuenta Microsoft personal con MFA propia:** el inicio de sesión con código de dispositivo, en
  una ventana privada, fuerza el segundo factor. Las fases 13 y 15 no lo necesitan (otras nubes),
  pero sí cualquier cuenta personal de Azure.

## 5. Pendiente con coste

Coste real de la capa base en Cost Management a las 24 h (esperado: < 0,01 €/día). Lo que necesite
la nube y no quepa en los 10 € de la fase irá a [pendientes-cloud.md](pendientes-cloud.md).

## 6. Preguntas y respuestas

Se añaden a [preguntas-y-respuestas.md](preguntas-y-respuestas.md) al cerrar la fase.
