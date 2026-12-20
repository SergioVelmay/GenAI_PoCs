# Fase 15 · Despliegue espejo en GCP

**Objetivo:** cerrar el triángulo con la tercera nube y las mismas evals. Una **capa sin coste**
queda levantada (1 € por periodo de facturación) y lo caro va en una **capa efímera** (10 € por
fase), según el [checkpoint S→13](fase-13-s-checkpoint.md#presupuesto). Rama `fase/15`, en el
worktree `GenAI_PoCs-15`, en paralelo con la 13 (AWS) y la 14 B (Azure).

| Subfase | Commit | Qué |
|---|---|---|
| 15.1 | `49234aa` | Proyecto y estado en Cloud Storage, etiquetas de capa, presupuesto mensual de 1 € y de la fase con avisos por Pub/Sub, `apply` de la capa base |
| 15.2 | (en curso) | Red de seguridad: adaptador de GCP del `cloud_sweeper` (Cloud Asset Inventory + borrado por tipo), en Cloud Run con Scheduler y el aviso del presupuesto |
| 15.3 | | Firestore como base vectorial sin coste (`find_nearest`) con los embeddings de Gemini |
| 15.4 | | Servicios en Cloud Run con escala a cero, Gemini en `eu` y observabilidad desde el primer cómputo |
| 15.5 | | CI con Workload Identity Federation: despliegue desde `main` y una PR sin credenciales |
| 15.6+ | | Capa efímera por sesiones: AlloyDB/Spanner (RAG Engine, Agent Search), Agent Runtime y evaluación online, GKE, Memorystore, Cloud Armor y Managed Kafka |

## Arquitectura

```mermaid
flowchart LR
  Dev["Portátil (gcloud aislado, ADC de usuario)"] -->|"terraform init/plan/apply"| ST["Estado en Cloud Storage"]
  Dev -->|"capa base (coste 0)"| PRJ["Proyecto genaipocs-dev"]
  Dev -.->|"flags *_enabled (por sesión)"| EF["Capa efímera"]
  PRJ --> BUD["Presupuestos (mes y fase)"]
  BUD -->|"aviso"| PS["Tema de Pub/Sub"]
  PS -.->|"15.2"| SW["Barrido"]
  SW -.->|"borra lo caducado o todo al 90 %"| EF
```

| Pieza | Dónde vive |
|---|---|
| Backend `gcs` (configuración parcial) | `infra/terraform/gcp/versions.tf` |
| Etiquetas de capa (`local.labels`, `local.ephemeral_labels`) | `infra/terraform/gcp/main.tf` |
| Presupuestos y tema de avisos | `infra/terraform/gcp/budget.tf` |
| Variables (`budget_limit`, `phase_budget`, `ephemeral_expires_on`) | `infra/terraform/gcp/variables.tf` y `terraform.tfvars.example` |
| Tests del presupuesto y las etiquetas | `infra/terraform/gcp/tests/budget.tftest.hcl` |
| Variables reales (proyecto, cuenta de facturación, correo) | `infra/terraform/gcp/terraform.tfvars` (ignorado por Git) |

## 15.1 · Capa base y presupuesto

**Arranque (una vez, fuera de Terraform).** El proyecto y el bucket del estado existen antes del
primer `init`: Terraform no puede guardar su estado en un bucket que él mismo crea.

```bash
export CLOUDSDK_CONFIG="$USERPROFILE/.gcloud-genaipocs"     # gcloud aislado
gcloud projects create genaipocs-dev-<sufijo> --name="Genaipocs dev" --labels=project=genaipocs,environment=dev,layer=base
gcloud billing projects link genaipocs-dev-<sufijo> --billing-account=<cuenta>
gcloud config set project genaipocs-dev-<sufijo>
gcloud auth application-default login                       # ADC de usuario, sin claves JSON
gcloud auth application-default set-quota-project genaipocs-dev-<sufijo>
# Terraform las necesita antes de poder habilitar las demás (data.google_project, presupuestos)
gcloud services enable cloudresourcemanager.googleapis.com serviceusage.googleapis.com billingbudgets.googleapis.com
gcloud storage buckets create gs://genaipocs-dev-<sufijo>-tfstate --location=europe-west4 \
  --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update gs://genaipocs-dev-<sufijo>-tfstate --versioning
```

**Capa base.** `terraform.tfvars` sale de la plantilla (proyecto, cuenta, correo y `phase_budget`).

```bash
cd infra/terraform/gcp
# Terraform (Go) no lee CLOUDSDK_CONFIG para el ADC: se le indica el fichero del perfil aislado
# (credenciales de usuario, no una clave de cuenta de servicio)
export GOOGLE_APPLICATION_CREDENTIALS="$CLOUDSDK_CONFIG/application_default_credentials.json"
terraform init -backend-config="bucket=genaipocs-dev-<sufijo>-tfstate"
terraform plan -out=base.tfplan      # leerlo: solo altas, nada con coste
terraform apply base.tfplan
```

Qué cambia en el módulo:

- **Estado en Cloud Storage** con bloqueo nativo del backend `gcs`: los worktrees no comparten el
  estado local y el de la 14 A no se toca. Versionado activado para recuperar un estado roto.
- **Etiquetas de capa** como en Azure (14 A.9): `layer = "base"` en todo por `default_labels` del
  provider, y `local.ephemeral_labels` (`layer = "ephemeral"` + `expires_on`) para lo que cobra
  por existir. GCP no admite `:` ni mayúsculas en los valores de las etiquetas: la caducidad va
  como `2026-12-20` o `2026-12-20t18-00z` (UTC).
- **Dos presupuestos**: mensual de 1 € (la capa sin coste) y de la fase con periodo propio,
  `custom_period`, de 11 € (1 + 10). Los dos avisan por correo y publican en el tema
  `billing.budget-alerts`, que leerá el barrido. La cuenta de sistema de Cloud Billing necesita
  `roles/pubsub.publisher` en el tema: la consola la añade sola, por API hay que darla.

### Resultados (medido el 19-12-2026)

**Arranque y `apply` de la capa base**

| Paso | Resultado | Tiempo | |
|---|---|---|---|
| Proyecto + vínculo a la facturación (EUR) | `billingEnabled = True` | < 1 min | ✅ |
| Bucket del estado en `europe-west4` | Versionado, acceso uniforme, sin acceso público, `layer=base` | < 1 min | ✅ |
| Primer `plan` | 403 `Cloud Resource Manager API has not been used in project` | — | ❌ |
| `plan` tras habilitar 3 APIs con `gcloud` | 128 altas, 0 cambios, 0 destrucciones | — | ✅ |
| `apply` | 126 de 128: el rol propio `mcpJwtSigner`, 403 `Identity and Access Management (IAM) API has not been used` | 3 min 58 s | ⚠️ |
| `depends_on` de las APIs en el rol, `plan` y `apply` | 2 altas; después, `plan` sin cambios (`-detailed-exitcode` = 0) | < 1 min | ✅ |

Conclusión: en un proyecto nuevo, todo recurso de una API que habilita el propio módulo necesita
`depends_on = [google_project_service.enabled]`; el resto ya lo tenía.

**Qué quedó creado**

| Recursos | Nº | Coste en reposo |
|---|---|---|
| APIs del proyecto | 33 | 0 € |
| Pub/Sub: 15 temas, 14 suscripciones y sus permisos | 72 | 0 € sin tráfico |
| Cuentas de servicio, roles, rol propio y suplantación | 14 | 0 € |
| Federación de GitHub (solo `main`) | 2 | 0 € |
| Presupuestos y canal de correo | 3 | 0 € |
| Bucket `rag-docs` vacío y sus permisos | 3 | 0 € vacío |
| RAG Engine en `Unprovisioned` | 1 | 0 € |

**Comprobaciones**

| Comprobación | Resultado | |
|---|---|---|
| Presupuesto mensual | `genaipocs-dev-monthly`: 1 EUR, `MONTH`, umbrales 0,5 / 0,9 / 1,0 + previsión al 1,0, tema `billing.budget-alerts` | ✅ |
| Presupuesto de la fase | `genaipocs-dev-phase`: 11 EUR, periodo propio, 0,5 / 0,9 / 1,0, mismo tema | ✅ |
| Etiquetas | `layer=base` en todo (Google añade `goog-terraform-provisioned=true`) | ✅ |
| Estado remoto | `gs://<proyecto>-tfstate/infra/gcp/default.tfstate` | ✅ |
| Suplantación desde local | `gcloud auth print-access-token --impersonate-service-account=genaipocs-dev-app@...` responde | ✅ |
| Coste real del día | Se mira en la facturación pasadas 24 h | ⏳ |

## 15.2 · Red de seguridad en Cloud Run

La misma regla que en Azure (`policy.py`, 14 A.9) con otro adaptador: borra lo efímero caducado y,
si el gasto de la fase pasa del 90 %, toda la capa efímera. El núcleo multinube (selector
`SWEEPER__CLOUD`, contrato `build_ports`) llegó a `main` en la PR #46; aquí va solo lo de GCP.

| Pieza | Azure (14 A.9) | GCP (15.2) |
|---|---|---|
| Listar | ARM: recursos del grupo | Cloud Asset Inventory: `searchAllResources` con `labels.layer:*` |
| Borrar | `DELETE` genérico por ID con la `api-version` del tipo | Tabla nombre completo → REST de cada servicio; tipo desconocido = rechazado |
| Gasto | `currentSpend` del presupuesto (se consulta) | Aviso del presupuesto por Pub/Sub (`costAmount` / `budgetAmount`), solo el de la fase |
| Disparo | Function App con temporizador | Cloud Run: `POST /run` (Scheduler, cada hora) y `POST /pubsub` (push del aviso) |
| Identidad | Identidad gestionada | Cuenta de servicio de Cloud Run (servidor de metadatos); en local, `gcloud` con suplantación |
| Seguro por defecto | Simulacro salvo `SWEEPER__APPLY=true` o el flag | Igual; además, nunca el proyecto |

Por qué así:

- **Solo lo etiquetado.** Sin filtro, el inventario del proyecto trae cientos de recursos sin
  coste ni etiquetas (cuentas de servicio, roles, APIs). Un recurso creado a mano sin `layer` no
  aparece: ese hueco lo cubre el presupuesto.
- **La Budget API no da el gasto actual**: solo lo trae el aviso. La pasada programada mira
  caducidades y el aviso decide el modo presupuesto. El aviso del presupuesto mensual (1 €) va al
  mismo tema y se confirma sin barrer.
- **Sin `google-auth` ni `google-cloud-*`**: REST con `httpx` y el token del servidor de metadatos.
  El paquete sigue pequeño y no cambia `uv.lock`, que es común a las tres fases.
- **Un aviso ilegible se confirma (204)**; un fallo de la API de GCP da 502 para que Scheduler lo
  apunte y Pub/Sub reintente.

| Pieza | Dónde vive |
|---|---|
| Adaptador (`AssetInventory`, `NotificationBudget`, `build_ports`) | `services/cloud_sweeper/src/cloud_sweeper/gcp.py` |
| Servicio HTTP (`/run`, `/pubsub`) | `services/cloud_sweeper/src/cloud_sweeper/gcp_http.py` |
| Tests (transporte HTTP falso) | `services/cloud_sweeper/tests/test_sweeper_gcp.py` y `test_sweeper_gcp_http.py` |

### Resultados en local (medido el 20-12-2026)

| Prueba | Resultado | |
|---|---|---|
| Tests del `cloud_sweeper` | 103 en verde (25 de `gcp.py`, 9 de `gcp_http.py`) | ✅ |
| Servicio en `127.0.0.1:8095`, aviso del presupuesto mensual | 204, sin barrer | ✅ |
| Aviso ilegible / ruta desconocida | 204 / 404 | ✅ |
| `POST /run` contra el proyecto real | 502: Cloud Asset API sin habilitar (403 `has not been used in project <n>`) | ⚠️ |

El 403 es el esperado: la API `cloudasset.googleapis.com` y los permisos de la cuenta del barrido
llegan con el Terraform de esta subfase.

## Verificación previa (19-12-2026)

| Comprobado | Resultado | Consecuencia | |
|---|---|---|---|
| Provider `google` y `google-beta` | 8.12.0 (17-11-2026) dentro de `~> 8.10` | Lock actualizado a la 8.12.0 | ✅ |
| Gemini Flash-Lite en `europe-west4` | Solo `global` y multirregión `eu` | El repo ya usa `eu` (`GeminiSettings.location`) | ⚠️ |
| Cloud Run y escala a cero | 180 000 vCPU-s, 360 000 GiB-s y 2 M de peticiones al mes gratis por cuenta de facturación; sin coste en reposo | Capa base | ✅ |
| Imágenes de `ghcr.io` en Cloud Run | Solo imágenes **públicas**; las privadas, por un repositorio remoto de Artifact Registry | GHCR público (decisión de la 15) | ⚠️ |
| Firestore | 1 GiB, 50 000 lecturas y 20 000 escrituras al día gratis en la base `(default)`; KNN se cobra como lecturas | Base vectorial sin coste (15.3) | ✅ |
| Cloud Storage | Capa gratuita solo en EE. UU.; en `europe-west4`, 0,018 €/GiB-mes | Estado por menos de 0,01 €/mes | ⚠️ |
| Scheduler, Secret Manager, Artifact Registry | 3 trabajos, 6 versiones y 0,5 GiB gratis **por cuenta de facturación** | Vigilar el total | ⚠️ |
| Presupuestos | Aviso por Pub/Sub varias veces al día (el primero puede tardar horas); no cortan el gasto | El barrido actúa al 90 % (15.2) | ⚠️ |
| *Spend caps* de Cloud Run y Agent Platform | Pausan el servicio con retraso (a veces más de 24 h); sin recurso en el provider 8.12 | Se valoran en la 15.2 con `gcloud` | ⚠️ |

Precios de Google en dólares, convertidos con 1 $ = 0,91 € (08-12-2026).

## Decisiones y límites

- **Imágenes en GHCR público** (decidido el 19-12-2026): Cloud Run las lee sin registro propio y
  sin coste. Agent Runtime puede exigir Artifact Registry: se resuelve en su sesión efímera.
- **Red de seguridad al 90 % del presupuesto de la fase** (decidido el 19-12-2026): el barrido borra
  toda la capa efímera, como en Azure. Se descarta desvincular la facturación al 100 % (el patrón
  de Google): es un tope real, pero para también la capa base y puede acabar borrando datos.
- **El proyecto y el bucket del estado se crean con `gcloud`**, no con Terraform: sin organización
  no hay dónde anidar un módulo de arranque, y son dos recursos de coste 0 que no se destruyen.

## Pendiente con coste

En [pendientes-cloud.md](pendientes-cloud.md#fase-0): las casillas de GCP que cierra cada subfase.

## Preguntas y respuestas

Se añaden a [preguntas-y-respuestas.md](preguntas-y-respuestas.md) al cerrar la fase.
