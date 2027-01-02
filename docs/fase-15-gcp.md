# Fase 15 · Despliegue espejo en GCP

**Objetivo:** cerrar el triángulo con la tercera nube y las mismas evals. Una **capa sin coste**
queda levantada (1 € por periodo de facturación) y lo caro va en una **capa efímera** (10 € por
fase), según el [checkpoint S→13](fase-13-s-checkpoint.md#presupuesto). Rama `fase/15`, en el
worktree `GenAI_PoCs-15`, en paralelo con la 13 (AWS) y la 14 B (Azure).

| Subfase | Commit | Qué |
|---|---|---|
| 15.1 | `49234aa` | Proyecto y estado en Cloud Storage, etiquetas de capa, presupuesto mensual de 1 € y de la fase con avisos por Pub/Sub, `apply` de la capa base |
| 15.2 | `bf2bb32`, `1cde632` | Red de seguridad: adaptador de GCP del `cloud_sweeper` (Cloud Asset Inventory + borrado por tipo), en Cloud Run functions con Scheduler y el aviso del presupuesto, desplegado en simulacro |
| 15.3 | `2e6e232`, `66d27fc` (PR #57) | Firestore como base vectorial sin coste (`findNearest`) con los embeddings de Gemini, aplicado e indexado |
| 15.4 | de `3ae02e6` a `f593f5f` (PR #57, #61, #83, #84) | Servicios en Cloud Run con escala a cero, Gemini en `eu` y observabilidad desde el primer cómputo: retrieval, edge, 4 de MCP y el especialista de conocimiento; Pub/Sub real comprobado |
| 15.5 | de `35651a7` a `5868a0f` (PR #97, #98) | CI con Workload Identity Federation: despliegue desde `main` y una PR sin credenciales |
| 15.6 | en curso | PostgreSQL (AlloyDB) y `ticketing_api` en Cloud Run: Terraform y permisos probados en local, sin aplicar |
| 15.7+ | | Resto de la capa efímera por sesiones: Spanner (RAG Engine, Agent Search), Agent Runtime y evaluación online, GKE, Memorystore, Cloud Armor y Managed Kafka |

## Arquitectura

```mermaid
flowchart LR
  Dev["Portátil (gcloud aislado, ADC de usuario)"] -->|"terraform init/plan/apply"| ST["Estado en Cloud Storage"]
  Dev -->|"capa base (coste 0)"| PRJ["Proyecto genaipocs-dev"]
  Dev -.->|"flags *_enabled (por sesión)"| EF["Capa efímera"]
  PRJ --> BUD["Presupuestos (mes y fase)"]
  BUD -->|"aviso"| PS["Tema de Pub/Sub"]
  PS -->|"push OIDC: /pubsub"| SW["Barrido (Cloud Run functions)"]
  SCH["Scheduler (cada hora)"] -->|"OIDC: /run"| SW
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

### Despliegue desde el código fuente

Sin imagen en GHCR (decidido con la coordinación): Terraform empaqueta el código en un zip y
**Cloud Run functions** (`google_cloudfunctions2_function`, GA) lo construye con Cloud Build y guarda
la imagen en un Artifact Registry propio. Se descartó `google_cloud_run_v2_service` con
`build_config`: ese bloque describe el build, pero Terraform no lo lanza.

| Pieza | Decisión |
|---|---|
| Función | Python 3.12, 1 instancia como máximo, 256 MB, escala a cero, simulacro (`sweeper_apply = false`) |
| Identidad de ejecución | Cuenta `genaipocs-dev-sweeper` con el rol propio `cloudSweeper`: buscar en Cloud Asset y 27 permisos `.delete`; nada de proyecto, facturación ni IAM |
| Identidad del build | Cuenta `genaipocs-dev-sweeper-build`: logs, lectura de las fuentes y escritura en su repositorio |
| Disparos | Scheduler (`0 * * * *`, UTC) y suscripción push al tema del presupuesto, los dos con OIDC; sin acceso anónimo |
| Imágenes | Repositorio `genaipocs-dev-sweeper`: guarda las 2 últimas y borra las de más de 1 día |

| Pieza | Dónde vive |
|---|---|
| Función, identidades, Scheduler y suscripción | `infra/terraform/gcp/sweeper.tf` |
| Entrada de la función (`sweeper = function_entry`) | `services/cloud_sweeper/gcp/main.py` y `requirements.txt` |
| Módulos del zip: núcleo común + `gcp.py` + `gcp_http.py`, sin el código de otras nubes (`sweeper_modules`) | `infra/terraform/gcp/sweeper.tf` y `services/cloud_sweeper/tests/test_sweeper_gcp_zip.py` |
| Tests (desactivado por defecto, mínimo privilegio, simulacro) | `infra/terraform/gcp/tests/sweeper.tftest.hcl` |

### Resultados en la nube (medido el 20-12-2026)

**`apply` en cuatro pasos**

| Paso | Qué pasó | |
|---|---|---|
| 1.er `apply` (19 altas) | 15 creadas; el build falla: `Access to bucket gcf-v2-sources-<n>-europe-west4 denied. You must grant Storage Object Viewer permission to genaipocs-dev-sweeper-build@...` | ❌ |
| 2.º: lectura de ese bucket con condición IAM | El mismo error: el permiso se concedió 10 s antes del build | ❌ |
| 3.º: `time_sleep` de 120 s tras los permisos del build | Build en 25,4 s, función, Scheduler y suscripción creados | ✅ |
| 4.º: arreglo de logs | El resumen de cada pasada llega a Cloud Logging | ✅ |

Conclusiones:

- **Cloud Run functions copia el zip a su propio bucket** (`gcf-v2-sources-<número>-<región>`, lo crea
  el servicio en el primer despliegue), y el build lee de ahí, no del bucket propio. El permiso va
  con una condición sobre el nombre de ese bucket para que no haga falta que ya exista.
- **IAM no es inmediato**: un permiso recién concedido puede tardar en valer. La espera solo corre
  cuando cambia algún permiso del build.
- **El runtime ya deja configurado el logging**: sin `force=True`, `basicConfig` no hace nada y las
  peticiones dan 200 sin ninguna línea del barrido.

**Comprobaciones**

| Prueba | Resultado | |
|---|---|---|
| `POST /run` sin identidad | 403 `The request was not authenticated` | ✅ |
| Scheduler forzado (`gcloud scheduler jobs run`) | 200 en 2,6 s | ✅ |
| `POST /run` con identidad | 200 en 2,2 s: 39 recursos `base`, 0 para borrar, `apply: false` | ✅ |
| Aviso simulado de la fase al 95 % (10,5 de 11 EUR) | 200: `budget_exceeded: true`, `spend_ratio: 0.9545`, nada efímero que borrar | ✅ |
| Aviso simulado del presupuesto mensual | 204, sin barrer | ✅ |
| Resumen en Cloud Logging | `sweeper: {"apply": false, ..., "reasons": {"base": 39}, ...}` | ✅ |
| Redespliegue con el zip mínimo (26-12-2026): `plan` de 1 alta, 1 cambio y 1 sustitución (solo el objeto del zip) | Build en 28,1 s; `/run` 200 en 3,5 s con 40 recursos `base` y el resumen en Cloud Logging | ✅ |

**Coste**

| Concepto | Medido | Capa gratuita (por cuenta de facturación) | Coste |
|---|---|---|---|
| Cloud Build | 4 builds: 19,8 + 15,4 (fallidos) + 25,4 + 20,4 s | 2.500 min al mes | 0 € |
| Artifact Registry | Imagen de 6,2 MB + 4,4 MB de caché | 0,5 GiB | 0 € |
| Scheduler | 1 trabajo | 3 trabajos | 0 € |
| Cloud Run functions | 24 pasadas al día de ~2 s con 256 MB | 180.000 vCPU-s y 360.000 GiB-s al mes | 0 € |
| Zip del código en `europe-west4` | 19 KB en el bucket propio y una copia en el del servicio | Sin capa gratuita en Europa | < 0,01 €/mes |

Fuera de la capa gratuita, Cloud Build cuesta 0,006 $/min (0,0055 €/min con 1 $ = 0,91 €,
08-12-2026): un despliegue del barrido, menos de 0,01 €.

## 15.3 · Firestore como base vectorial sin coste

La base vectorial de la capa base de GCP. Agent Retrieval (antes Vector Search 2.0), Vector Search
y RAG Engine cobran por nodo u hora y siguen en la capa efímera. Firestore cobra por operación y
tiene una capa gratuita diaria en la base `(default)`: con el corpus de la PoC (~130 chunks), cada
búsqueda cuesta unas pocas lecturas de las 50 000 gratis al día.

| Pieza | Azure | AWS | GCP (15.3) |
|---|---|---|---|
| Servicio | Cosmos DB for NoSQL (DiskANN) | S3 Vectors | Firestore (índice vectorial *flat*) |
| Cobro | Capacidad o serverless | Por GB y por consulta | Por operación; capa gratuita diaria |
| Búsqueda | `VectorDistance`, BM25 e híbrida | Solo vector | Solo vector (`findNearest`, coseno) |
| Filtro | `WHERE` con parámetros | `$eq`/`$and` | `where` + un índice compuesto por combinación |
| Identidad | Entra ID (rol de datos) | Rol IAM | Cuenta de la app con `roles/datastore.user` |

Por qué así:

- **Un índice para todas las combinaciones de filtros.** `findNearest` con `where` exige un índice
  vectorial compuesto con los campos del filtro, y la API admite cualquier subconjunto de los 6
  filtros (64 combinaciones). Cada chunk guarda en `facets` una clave por subconjunto de sus valores,
  siempre con su ACL, y la consulta pide una sola con `array-contains`. Con ~130 chunks y 4–5 filtros
  por chunk son unos miles de entradas en el índice; lo que ocupen se mide en la nube.
- **Una consulta por ACL**, porque `array-contains` admite un valor: con 1–3 ACL por usuario, 1–3
  consultas en paralelo que se mezclan por score. La ACL sigue en el servidor y se vuelve a
  comprobar en cada resultado, como en las otras nubes.
- **REST con `httpx`** y las credenciales de `gcp_auth`, sin `google-cloud-firestore`: no cambia
  `uv.lock`, que es común a las tres fases.
- **Solo vector**: la edición Standard no tiene búsqueda de texto. BM25 e híbrida dan 503
  (`RetrievalUnavailableError`), como el emulador de Cosmos DB.
- **Derecho al olvido (RGPD, art. 17)**: borrar un documento (`indexer.producer --delete ID`)
  borra sus chunks de Firestore con los ids del ledger; un test lo comprueba con el indexer real.
  `forget_ledger gcp_firestore` no borra datos: solo vale tras recrear la base vacía.

| Pieza | Dónde vive |
|---|---|
| `FirestoreVectorStore` (indexer) y `FirestoreRetrieval` (retrieval) | `packages/genaipocs_core/src/genaipocs_core/adapters/gcp_firestore.py` |
| `INDEXER__VECTOR_STORE=gcp_firestore`, `RETRIEVAL__BACKEND=gcp_firestore`, `GCP_FIRESTORE__*` | `services/indexer`, `services/retrieval`, `genaipocs_core/config.py` y `.env.example` |
| Base `(default)`, índice vectorial (`facets` + `embedding`, 1024 dimensiones) y permiso de la app | `infra/terraform/gcp/firestore.tf` (`firestore_enabled`) |
| Tests (Firestore falso con `httpx.MockTransport`; plan simulado) | `packages/genaipocs_core/tests/test_gcp_firestore.py` y `infra/terraform/gcp/tests/firestore.tftest.hcl` |

### Resultados en local (medido el 26-12-2026)

| Prueba | Resultado | |
|---|---|---|
| Tests del adaptador | 22 en verde: tipos, `facets`, upsert por lotes de 500, ACL en el servidor, una consulta por ACL, padres, errores y la supresión de un documento | ✅ |
| Puntos de entrada | Settings, rama del indexer y selector del retrieval, sin red | ✅ |
| `terraform test` de Firestore | 4 en verde: apagado por defecto, `(default)` en `europe-west4`, índice y permiso | ✅ |

### Resultados en la nube (medido el 26-12-2026)

**`apply` y prueba de humo**

| Paso | Resultado | |
|---|---|---|
| `plan` | 4 altas: API, base `(default)` (Standard, nativa, sin PITR), índice y `roles/datastore.user` | ✅ |
| `apply` | 6 min 30 s, de ellos 5 min 57 s el índice vectorial; después `plan` sin cambios | ✅ |
| Índice `knowledge_vectors` | `READY` | ✅ |
| Prueba de humo: 3 documentos con embeddings locales (hashing, coste 0) y la cuenta de la app suplantada | Firestore acepta el vector como mapa `__vector__`; con filtro usa el índice (sin `FAILED_PRECONDITION`) | ✅ |
| Filtros en la prueba de humo | Sin filtro, 2 públicos; `language=es`, 1; `doc_type` + `language=en`, 1; con `public` + `internal`, también el interno | ✅ |
| ACL y modos | Chunk interno con alcance público: `None`; `hybrid`: `RetrievalUnavailableError` | ✅ |
| Borrado de los 3 documentos | 0 resultados después | ✅ |

**Corpus clasificado con Gemini**

Con el indexer de la aplicación (`DocumentIndexer`, chunker `sentence-80-15`, `gemini-embedding-001` a
1024 dimensiones) y el ledger en memoria: se mide Firestore y Gemini, sin el broker ni PostgreSQL.

| Medida | Resultado | |
|---|---|---|
| Ingesta | 116 documentos (114 públicos, 2 internos) → 131 chunks en 226 s, uno a uno | ✅ |
| Embeddings | 131 textos en 116 llamadas | ✅ |
| Republicar sin cambios | 116 `unchanged`, 0 embeddings y 0 escrituras | ✅ |
| Claves en `facets` | ~4 700 (suma por documento): las entradas del índice | ✅ |
| Búsqueda con alcance público (embedding + Firestore) | p50 1 025 ms · p95 1 519 ms, 10 consultas con y sin filtros, 5 resultados cada una | ✅ |
| Búsqueda con `public` + `internal` (2 consultas en paralelo) | p50 3 784 ms · p95 8 046 ms | ⚠️ |

Desglose (10 consultas, desde el portátil):

| Tramo | p50 | Máx. |
|---|---|---|
| Gemini `embed_query` | 660 ms | 929 ms |
| Firestore, una ACL | 634–756 ms | 922 ms |
| Firestore, dos ACL en paralelo | 1 146 ms | 4 868 ms |

La segunda consulta en paralelo abre otra conexión TLS y es la que da los picos; con HTTP/2 no
mejoró (mismo día, más ruido de red). Para el retrieval con usuarios internos, desde Cloud Run en
la misma región (15.4) se vuelve a medir antes de cambiar nada.

**Coste**

| Concepto | Medido o estimado | Capa gratuita diaria | Coste |
|---|---|---|---|
| Escrituras | 131 documentos (más 3 de la prueba de humo) | 20 000 | 0 € |
| Lecturas por búsqueda | 5 documentos + 1 por cada 100 entradas del índice recorridas (2 con ~130 chunks) | 50 000 (~7 000 búsquedas) | 0 € |
| Almacenamiento | Documentos y ~4 700 entradas con vector: decenas de MB (se mira en la consola) | 1 GiB | 0 € |
| Embeddings de Gemini | ~131 textos de ~100 palabras | Sin capa gratuita | < 0,01 € |

## 15.4 · Servicios en Cloud Run

Los servicios de la aplicación pasan a Cloud Run con las mismas imágenes que Azure y AWS: las de
GHCR que publica la CI al fusionar en `main`, variante `gcp-`, firmadas con cosign y **fijadas por
digest**. Se empieza por el retrieval sobre Firestore (15.3): es el que da sentido a la base
vectorial y donde se vuelve a medir la latencia con dos ACL desde la misma región.

| Pieza | Azure (14 B) | AWS (13) | GCP (15.4) |
|---|---|---|---|
| Cómputo con escala a cero | Container Apps | ECS Fargate / App Runner | Cloud Run (`cpu_idle`) |
| Embeddings | Foundry | Bedrock (Titan v2) | Gemini en `europe-west4` (la multirregión `eu` no los sirve) |
| Imagen | GHCR por digest | GHCR (ECR donde se exige) | GHCR por digest, sin registro propio |
| Identidad | Managed Identity | Rol de tarea | Cuenta de servicio `genaipocs-dev-app` |
| Telemetría | Sidecar del collector | Sidecar ADOT | Sidecar del collector (`collector-gcp.yaml`) |
| Quién puede llamar | Entra ID | IAM / SigV4 | `roles/run.invoker` (ID token de Google) |

**Imágenes: GHCR directo, sin repositorio remoto** (criterio de la coordinación para las tres
nubes, 26-12-2026). Cloud Run admite imágenes públicas de GHCR y las guarda en caché hasta 1 h;
Google recomienda un repositorio remoto de Artifact Registry por disponibilidad, pero en un
laboratorio pesan más su almacenamiento y su limpieza. Solo hay registro propio donde el servicio
lo exige (ECR para Lambda con contenedor y AgentCore en la 13). Como la `gcp-sha-07dc61c` (20-12)
no llevaba el adaptador de Firestore, su código se adelantó a `main` en la PR #57 para que la CI
publicara una imagen que lo lleve.

| Decisión | Por qué |
|---|---|
| Digest obligatorio (`retrieval_image` lo valida) | Una etiqueta se mueve; el digest es lo que firmó la CI y lo que se probó |
| Collector como sidecar con la configuración en una variable (`--config=env:`) | Sin Secret Manager ni imagen propia: el mismo `infra/otel/collector-gcp.yaml` de la 11.G1 |
| Observabilidad desde el primer cómputo | La primera petición ya deja traza en Cloud Trace y métricas en Managed Prometheus |
| `cpu_idle` y escala a cero, máximo 2 instancias | 0 € en reposo (capa base); el tope limita el coste de un bucle |
| Ingress público con IAM | Sin `roles/run.invoker` (o `run.routes.invoke`), 403 antes del contenedor; VPC y `INTERNAL_ONLY` cuando haya algo que proteger dentro |
| Precondición: Firestore activo | El retrieval no arranca sin su base; falla el `plan`, no la primera petición |

CPU: al principio con `cpu_idle` (facturación por petición); las trazas no salían y se pasó a CPU
siempre asignada mientras vive la instancia (`services_cpu_idle = false`, ver más abajo).

**Por comprobar al desplegar el edge** (lección de la 14 B.5, de la coordinación): en Container
Apps, `--forwarded-allow-ips` apuntaba a la subred pero Envoy llegaba desde `100.100.0.0/17`, así
que uvicorn tomaba la IP del proxy como cliente y todos los anónimos compartían la cuota del rate
limiting. La prueba del 429 pasaba igual (misma IP); solo lo destapó la IP de origen en las trazas.
En GCP, `edge_armor.tf` sobrescribe el `command` sin `--forwarded-allow-ips`, así que uvicorn solo
confía en `127.0.0.1`. Antes de dar el edge por bueno:

1. Ver desde qué IP llega el front de Cloud Run (o el balanceador con Cloud Armor) al contenedor y
   cómo rellena `X-Forwarded-For`.
2. Fijar `--forwarded-allow-ips` a ese origen, y solo a ese.
3. Comprobar en Cloud Trace que `client.address` es la IP del cliente, además del 429 (con dos IP
   de origen distintas: cada una con su cuota).

### Resultados en local (medido el 26-12-2026)

| Comprobación | Resultado | |
|---|---|---|
| `terraform test` de los servicios | 6 en verde: apagado por defecto, sin imagen no hay servicio, etiqueta sin digest rechazada, sin Firestore falla, escala a cero con Firestore y Gemini en `eu`, sidecar con observabilidad | ✅ |
| Collector 0.167.0 con la configuración por variable (`validate --config=env:`) | Válida; control con un receptor inexistente: falla | ✅ |

### Primer `apply` (26-12-2026): dos rechazos

El `plan` traía 44 altas, sin cambios ni borrados. El `apply` creó 39 y la API rechazó 5: el
retrieval, su permiso de invocación (depende de él) y 3 alertas.

| Qué pasó | Causa | Arreglo | |
|---|---|---|---|
| `Mixing ghcr.io container images with images from other registries… is not supported` | El retrieval venía de GHCR y el collector de Docker Hub: Cloud Run no mezcla registros en un servicio con imágenes de ghcr.io | Collector desde GHCR, la réplica oficial del contrib (`ghcr.io/open-telemetry/opentelemetry-collector-releases/…:0.167.0`, el mismo digest); `collector_image` exige GHCR y un test lo comprueba | ✅ |
| `Evaluation interval must be at least 1h for a lookback window of 8d, but the evaluation interval is 5m` | Las 3 alertas `DistributionDrift` miran 8 días (7 d con 1 d de desfase) y el generador solo tenía dos escalones: 60 s y 300 s | Tercer escalón en `cloud_monitoring.py` (hasta 25 h: 60 s; hasta 7 d: 300 s; más: 3.600 s), con un test de los tres bordes; `alert_policies.json` regenerado: solo cambian esas 3 | ✅ |

Las otras 33 alertas, el canal de guardia, la retención y exclusiones de logs y los permisos del
collector quedaron creados en ese primer `apply`.

**Efecto secundario: el resumen del barrido dejó de llegar a Cloud Logging** (lo vio la
coordinación el 26-12-2026). El Scheduler seguía recibiendo 200 cada hora, pero la última línea
`sweeper: {...}` era de las 12:28 UTC, justo antes del `apply`. La exclusión `debug-logs` filtraba
`severity<=DEBUG`, y DEFAULT está por debajo de DEBUG: es la severidad de cualquier línea de texto
sin JSON, y el barrido escribe su resumen así por stderr. Medido con `gcloud logging read`: en el
servicio solo llegaban `INFO` (peticiones y sistema), y las líneas de stderr sin severidad, la del
resumen, eran justo las anteriores al `apply`.

| Antes | Ahora | |
|---|---|---|
| `severity<=DEBUG`: se pierden DEBUG y DEFAULT | `severity=DEBUG`: solo DEBUG | ✅ |

El test de observabilidad comprueba el filtro exacto. Las aplicaciones no tenían el problema: con
`TELEMETRY__LOG_FORMAT=gcp` cada línea lleva su severidad.

### Segundo `apply` y primeras pruebas (26-12-2026)

`plan` con 5 altas y 1 cambio en sitio (el filtro); `apply` en 1 min 33 s, de ellos 1 min 14 s el
servicio. Pruebas desde el portátil con un ID token del usuario:

| Prueba | Resultado | |
|---|---|---|
| Sin token | 403 de Cloud Run, antes del contenedor | ✅ |
| `/health` | 200: `gcp_firestore`, embeddings `gcp`, reranker local | ✅ |
| `/search/hybrid` | 503 "Firestore Standard no tiene búsqueda de texto: solo el modo vector" | ✅ |
| `/search/vector` | 502 "Respuesta del modelo no valida" en todas las consultas | ❌ |
| IP de cliente que ve uvicorn | `169.254.169.126`: el front de Cloud Run, no el cliente (dato para el edge) | ⚠️ |

**Qué pasaba con el 502:** el error de Gemini (`LLMError`) llegaba al manejador sin log. La misma
composición en local funcionaba porque el `.env` de Sergio no usa `eu`. Probado con la cuenta de la
app en las tres ubicaciones:

| `GEMINI__LOCATION` | `gemini-embedding-001` | |
|---|---|---|
| `eu` (valor por defecto desde la S.6) | 404 NOT_FOUND: la multirregión no sirve el modelo | ❌ |
| `europe-west4` | 1024 dimensiones | ✅ |
| `global` | 1024 dimensiones | ✅ |

Arreglo: el retrieval usa la región del proyecto (`europe-west4`), que mantiene los datos en la UE.
Los servicios que necesiten chat en `eu` y embeddings a la vez necesitarían una ubicación propia
para los embeddings (`GEMINI__EMBEDDING_LOCATION`, opcional: visto bueno de la coordinación, llega con los agentes).

### Retrieval funcionando (medido el 26-12-2026)

Tercer `apply` (1 cambio en sitio, `GEMINI__LOCATION`: 33 s, revisión nueva). Mismas 10 consultas
que en la 15.3, con un ID token del usuario:

| Medida | Antes (portátil → Gemini y Firestore, 15.3) | Ahora (Cloud Run en la región) | |
|---|---|---|---|
| Búsqueda vector, alcance público (servidor, log de peticiones) | — | p50 156 ms · máx 434 ms | ✅ |
| Búsqueda vector vista desde el portátil | p50 1.025 ms · p95 1.519 ms | p50 266 ms · p95 444 ms | ✅ |
| Resultados | 5 por consulta | Los mismos documentos y puntuaciones (p. ej. `policy-candlelit-es::0000` 0,805) | ✅ |
| ACL | Solo `public` | Solo `public` (la API HTTP no admite otro alcance) | ✅ |
| Filtro `doc_type` (422 en la imagen de la #57; arreglado en la PR #61) | — | En local, misma composición: 200, 5 resultados `policy` y `es`; en Cloud Run, con la imagen siguiente | ⚠️ |

**Resumen del barrido de vuelta:** la línea `sweeper: {...}` vuelve a llegar desde las 17:00 UTC.
Faltaron los resúmenes de las 13:00 a las 16:00 (de las 12:52, `apply` de observabilidad, a las
16:39, `apply` del arreglo). El barrido clasifica ahora 77 recursos como `base` (antes 40: alertas,
servicio y demás de la 15.4), ninguno a borrar.

**Trazas con `cpu_idle`:** de 11 peticiones, en Cloud Trace hay 1 traza completa de la aplicación
(`POST /search/vector` → `retrieval knowledge` → `search`); el resto solo con los spans del front de
Cloud Run. Es el límite apuntado arriba: entre peticiones, ni el SDK ni el collector tienen CPU para
vaciar sus lotes. Se vuelve a mirar cuando la instancia se apague (sale lo pendiente) antes de
decidir entre `cpu_idle = false` (facturación por instancia) y exportar al final de cada petición.

La latencia con dos ACL se midió el 01-01-2027 con un trabajo puntual de Cloud Run (siguiente sección): ni los agentes
ni la API HTTP del retrieval buscan con otro alcance que el público.

**Trazas al apagarse la instancia:** la instancia se apagó a las 17:34 UTC y seguía sin haber
trazas de la aplicación de esas 11 peticiones (0 de 11; solo los spans del front). Con `cpu_idle`
los lotes del SDK y del collector no se vacían ni al final. Container Apps deja CPU unos minutos tras
la última petición (la 14 B: 30 de 30 trazas); en Cloud Run hay que pedirlo:

| Opción | Coste | Trazas | |
|---|---|---|---|
| `cpu_idle = true` (por petición) | CPU solo en peticiones | Se pierden | ❌ |
| `cpu_idle = false` (por instancia) | CPU mientras vive la instancia (~15 min tras la última petición); 0 € en reposo y dentro de la capa gratuita | Salen con el lote | ✅ elegida |
| Vaciar los lotes al final de cada petición | Código común y latencia en cada respuesta | Salen | Aparcada |

### Edge sin balanceador (15.4)

Decisión de Sergio (26-12-2026): el edge entra en la 15.4 sin coste, en Cloud Run directo; el
balanceador con Cloud Armor, Memorystore y Cloud SQL quedan para la sesión efímera de la 15.6+.

| Pieza | En la 15.4 | En la 15.6+ |
|---|---|---|
| Entrada | Cloud Run directo, privado con IAM (`X-Serverless-Authorization`) | Balanceador externo + Cloud Armor (`edge_armor.tf`) |
| Identidad | JWT de Google (`accounts.google.com` + JWKS) con audience propio; sin token, anónimo por IP | Igual o el IdP elegido |
| IP del cliente | `--forwarded-allow-ips 169.254.0.0/16`: solo el front de Cloud Run | La subred del balanceador |
| Rate limiting y caché | En memoria por instancia (máximo 2) | Valkey en Memorystore |
| Respuesta | Extractiva, retrieval en proceso sobre Firestore | La misma o con LLM |
| Casos | Desactivados | PostgreSQL (Cloud SQL) |

`edge_enabled` y `edge_armor_enabled` crean el mismo servicio: una precondición impide activar los
dos.

### Edge y trazas en Cloud Run (medido el 26-12-2026)

Cuarto `apply`: 1 alta (edge) y 1 cambio en sitio (retrieval con la imagen `gcp-sha-95ac54e` y CPU
asignada), en 1 min 13 s. Coste en reposo: 0 € (los dos escalan a cero; `min_instance_count = 0`).

| Prueba | Resultado | |
|---|---|---|
| Retrieval, filtro `doc_type=policy` + `language=es` (422 antes de la #61) | 200, 5 resultados `policy` | ✅ |
| Retrieval, 10 consultas desde el portátil | p50 264 ms · p95 366 ms | ✅ |
| Edge sin ID token de Cloud Run | 403 | ✅ |
| Edge, token roto en `Authorization` | 401 (no se degrada a anónimo) | ✅ |
| Edge, token de identidad de Google (audience `api://genaipocs-edge`) | Aceptado (pasa a la búsqueda) | ✅ |
| Edge, anónimo: 7 peticiones en un minuto | 5 pasan, la 6.ª y la 7.ª dan 429 con `Retry-After: 12` | ✅ |
| IP del cliente en uvicorn y en la traza (`net.peer.ip`) | La IP pública del cliente, la misma que `httpRequest.remoteIp` del log de Cloud Run (antes, `169.254.169.126`) | ✅ |
| Edge, `/ask` | 503: el asistente busca en modo híbrido y Firestore solo tiene vector | ❌ |

**El 503 del edge:** `assistant.py` construye `RetrievalRequest(question, ...)` con la estrategia
por defecto, `hybrid`, y el adaptador de Firestore la rechaza (solo vector). Arreglo en la PR #67
(`EDGE__RETRIEVAL_STRATEGY`, `hybrid` por defecto); el Terraform del edge pone `vector`. Desplegado y
medido en el apartado siguiente.

**Trazas: la causa principal no era la CPU.** Al contar trazas por id se ve el porqué:

| Peticiones | Trazas con spans de la aplicación | |
|---|---|---|
| 11 sin `traceparent`, con `cpu_idle` (17:19) | 0 de 11; Cloud Run solo muestreó 1 | ❌ |
| ~25 sin `traceparent`, con CPU asignada (17:58) | 2; Cloud Run muestreó 4 | ⚠️ |
| 10 con `traceparent` muestreado (`-01`), con CPU asignada (18:07) | 10 de 10 | ✅ |

El front de Cloud Run decide el muestreo de cada petición y lo manda en `traceparent`; el SDK usa
`ParentBased(TraceIdRatioBased(...))`, que respeta esa decisión, así que una petición que Cloud Run
no muestrea no deja spans de la aplicación aunque `TELEMETRY__SAMPLE_RATIO=1.0`. Con `cpu_idle`, la
única petición muestreada tampoco dejó spans (1 caso: indicio, no prueba), por lo que se mantiene
la CPU asignada. Para ver todas las peticiones en el laboratorio: que el cliente mande `traceparent`
con `-01` (lo hacen el edge y los agentes hacia dentro) o un muestreador que no siga al padre remoto
no muestreado (cambio común, aparcado).

### `/ask` del edge con `vector` (medido el 26-12-2026)

Quinto `apply`: 1 cambio en sitio (imagen `gcp-sha-73cc932` y `EDGE__RETRIEVAL_STRATEGY=vector`), en
1 min 14 s. 18 peticiones a `/ask`: 12 con token de Google y 6 anónimas.

| Prueba | Antes (`hybrid`) | Ahora (`vector`) | |
|---|---|---|---|
| `/ask` con token de Google | 503 | 200 en 12 de 12 | ✅ |
| `/ask` anónimo | 503 en las 5 primeras, 429 en la 6.ª | 200 en las 5 primeras, 429 en la 6.ª (`Retry-After: 11`) | ✅ |
| `/ask` sin permiso de Cloud Run | 403 | 403 | ✅ |
| Trazas con spans de la aplicación (`traceparent` muestreado) | — | 18 de 18 | ✅ |
| Pregunta repetida | — | `cache=miss`: la caché semántica está desactivada | ⚠️ |
| Pregunta fuera de tema («¿Cuál es la capital de Mongolia?») | — | 200 con una FAQ de Mexico City; no se abstiene | ❌ |

| Latencia de `/ask` | p50 | Máx. |
|---|---|---|
| Desde el portátil, con token, sin contar la primera (n = 9) | 317 ms | 400 ms |
| Primera petición con token | 1.163 ms (1 caso) | |
| En el servidor, según las trazas (n = 18, incluye el 429) | 150 ms | 580 ms |
| De ellos, la búsqueda (embedding + Firestore, n = 17) | 148 ms | 341 ms |

- **Caché semántica:** no hay umbral calibrado para los embeddings de GCP (`CALIBRATED_THRESHOLDS` solo
  tiene `hashing` y `azure`), y sin calibrar se desactiva a propósito: un umbral a ojo daría
  respuestas de otra pregunta. Resuelto en la PR #68; medido abajo.
- **Fuera de tema:** en modo extractivo, la búsqueda vectorial siempre devuelve los vecinos más cercanos
  y el asistente solo se abstiene si no hay ninguno (`RetrievalService.answer`, código común a las
  tres nubes). Falta una puntuación mínima, calibrada por motor y métrica, o el modo con LLM.

Qué pasó, con la puntuación (coseno) que da el retrieval desplegado al primer resultado:

| Pregunta | Primera fuente | Puntuación | |
|---|---|---|---|
| ¿Cuál es la capital de Mongolia? | `faq-mexico-city-es` | 0,518 | ❌ Debería abstenerse |
| ¿Cuándo abren las puertas en Barcelona? | `faq-barcelona-es` | 0,764 | ✅ |
| ¿Puedo pedir un reembolso 24 horas antes del concierto? | `policy-theatre-es` | 0,771 | ⚠️ Política de otra categoría (teatro) |
| What is the refund policy for tours? | `policy-tours-en` | 0,751 | ✅ |

Hay margen entre 0,52 y 0,75, pero son cuatro preguntas: orienta, no fija un umbral. La tercera
muestra además que una puntuación alta no garantiza la fuente correcta.

### Caché semántica del edge (medido el 27-12-2026)

Umbral de 0,90 calibrado con los embeddings de Gemini (PR #68) e imagen `gcp-sha-a9476a3`. Tres
preguntas, cada una repetida tres veces, y dos paráfrasis:

| Prueba | Antes | Ahora | |
|---|---|---|---|
| Pregunta repetida | `miss` | `hit` en 9 de 9, con la misma respuesta | ✅ |
| Paráfrasis («¿Qué ocurre si cancelan el evento?») | — | `hit` en 2 de 2 | ✅ |
| Latencia con `hit`, desde el portátil (n = 11) | — | p50 270 ms, máx. 375 ms | ✅ |

El ahorro de tiempo es pequeño (el 26-12, sin caché, el p50 era de 317 ms) porque el edge responde en
modo extractivo: la caché evita Firestore, no una llamada al LLM. Dos paráfrasis no miden la tasa de
aciertos falsos; eso lo hace el informe de la calibración (`docs/fase-10-escala.md`).

### Servidores MCP y gateway: Terraform

`mcp_services.tf` (`mcp_services_enabled`, apagado por defecto) crea cuatro servicios en Cloud Run con
la imagen común `genaipocs-mcp-servers`: `catalog`, `ticketing`, `refunds` y el gateway propio.

```mermaid
flowchart LR
  AG["Agente<br/>(cuenta de la aplicación)"] -->|"ID token de Google +<br/>token del cliente"| GW["Gateway MCP<br/>(cuenta que firma)"]
  GW -->|"ID token de Google +<br/>JWT de signJwt (aud = catalog)"| C["catalog"]
  GW -->|"aud = ticketing"| T["ticketing"]
  GW -->|"aud = refunds"| R["refunds"]
  C & T & R -.->|"15.6+"| API["ticketing_api<br/>+ PostgreSQL"]
```

| Capa | Cabecera | Quién la comprueba | Si falta |
|---|---|---|---|
| Cloud Run (IAM) | `X-Serverless-Authorization`: ID token de Google, audience = URL del servicio | Cloud Run, antes de arrancar el contenedor | 403, sin gasto |
| Aplicación (OAuth 2.1) | `Authorization`: token del cliente (gateway) o JWT de `signJwt` (servidores) | FastMCP, con el JWKS del emisor | 401 |

- **¿No se había descartado esa cabecera?** En los especialistas A2A (9.G4), sí: allí el contenedor
  vuelve a verificar el propio ID token, y Cloud Run le quita la firma si llega en
  `X-Serverless-Authorization`. Aquí el contenedor verifica otro token, el de `Authorization`, que
  pasa intacto (así funciona ya el edge).
- **Quién invoca a quién:** `run.invoker` por servicio. La aplicación solo invoca al gateway; a cada
  servidor solo lo invoca el gateway. Cada servidor tiene su cuenta, con permiso solo de telemetría.
- **Sin sesiones en memoria** (`FASTMCP_STATELESS_HTTP=true`): con dos instancias, una sesión
  guardada en una se perdería al caer en la otra.
- **Token de entrada del gateway:** con `identity_platform_enabled`, el del cliente (`customer_id`).
  Sin él, un ID token de Google: prueba el circuito, pero su `sub` no es un cliente de Genaipocs.
  ⚠️ Activar Identity Platform **no se deshace**, tampoco con `terraform destroy`: lo decide Sergio.
- **Sin datos todavía:** las tools llaman a `ticketing_api`, que necesita PostgreSQL (de pago por
  horas, sesión de la 15.6+). Hasta entonces se pueden probar la autenticación, `tools/list`, la
  política por tool y las trazas.
- **Cambio en el código (PR #70, desde `main`, para que llegue a la imagen):** el gateway manda la
  primera cabecera a los servidores; sin ella, Cloud Run respondería 403.
- **Coste:** 0 € en reposo. Una llamada puede despertar los cuatro servicios (2 vCPU cada uno, con el
  collector) unos 15 minutos: ~7.200 vCPU-s de los 240.000 gratuitos al mes.

`terraform test`: 7 casos (apagado por defecto, imagen por digest, puertos, sin estado, invocadores,
token acordado entre gateway y servidores, Identity Platform y telemetría).

### Servidores MCP en Cloud Run (medido el 27-12-2026)

**Primer `apply`, a medias:** el edge y el gateway, bien; `catalog`, `ticketing` y `refunds` no
arrancaron. Qué pasó, literal del log:

```text
ValueError: TELEMETRY__LOG_FORMAT=gcp necesita GCP__PROJECT (ruta de la traza).
```

El Terraform solo daba `GCP__PROJECT` al gateway. Los tests del módulo comprueban el plan, no que el
contenedor arranque con esas variables. Arrancar la imagen en local por su *digest* con las variables
del plan reprodujo el fallo y confirmó el arreglo (`/health` en 3–4 s, 91 MiB de 512). El segundo
`apply` (6 nuevos, 1 cambio y 3 reemplazos de los servicios que nunca arrancaron) tardó 1 min.

| Llamada directa a `catalog` | Respuesta | Quién responde | |
|---|---|---|---|
| ID token de Google y JWT, los dos buenos | 200 | Servidor MCP | ✅ |
| Sin ninguna cabecera | 403 | Cloud Run | ✅ |
| Solo el JWT, sin ID token | 401 | Cloud Run: toma `Authorization` como suya | ✅ |
| ID token bueno y JWT roto | 401 | Servidor MCP | ✅ |
| ID token bueno y JWT de otro servidor | 401 | Servidor MCP | ✅ |
| ID token de la aplicación (sin permiso) y JWT bueno | 403 | Cloud Run | ✅ |

La primera fila confirma lo que no habíamos encontrado escrito: con las dos cabeceras,
`Authorization` llega al contenedor con la firma intacta.

| Por el gateway, con la cuenta de la aplicación | Resultado | |
|---|---|---|
| `tools/list` | 6 tools de los tres servidores; p50 199 ms, máx. 334 ms (n = 7, sin la primera) | ✅ |
| `search_events` con `limit: 50` | «Denegado por la política del gateway: search_events: limit como máximo 5» | ✅ |
| `request_refund` sin motivo | «Denegado por la política del gateway: request_refund: reason no puede estar vacío» | ✅ |
| `search_events` y `list_my_orders` válidas | «El servicio de ticketing no está disponible ahora.» (falta `ticketing_api`, 15.6+) | ⚠️ Esperado |
| Trazas | Una sola traza con gateway, servidor y tool | ✅ |

Paso por cero, con un cliente MCP abierto y sin tráfico (1 caso):

| Hora (UTC) | Qué pasó | |
|---|---|---|
| 10:14:25 | El cliente lista las 6 tools y se queda quieto | |
| 10:29:29–10:29:36 | Los cuatro contenedores se apagan solos, a los 15 min | ✅ |
| 10:32:57 | 5 peticiones sin cabeceras a `catalog`: 403, y sigue en 0 instancias (ningún arranque en el log) | ✅ Sin gasto |
| 10:36:18 | El mismo cliente, sin reconectar, vuelve a listar las 6 tools: 38,05 s en frío | ⚠️ Lento |
| 10:36:56 | Otra vez, en caliente: 0,43 s | ✅ |

- **Sin sesiones en memoria, el cliente se recupera solo:** no ve ningún error, solo la espera.
- **El arranque en frío va en cadena:** el gateway arranca a las 10:36:20 y, ya listo, despierta a los tres
  servidores a las 10:36:39. 38 s superan el tiempo de espera habitual de un agente. Con clientes
  reales haría falta una instancia mínima en el gateway, que se paga por horas; en la PoC, se
  acepta y se despierta antes de medir.

Lo que hemos aprendido:

- **`run.invoker` tarda en propagarse:** hasta unos 45 s después del `apply`, `catalog` respondió 403
  a llamadas con los dos tokens buenos; después, 200 sin cambiar nada. No es un fallo del token.
- ⚠️ **Lista parcial en silencio:** durante esos segundos, `tools/list` del gateway respondía 200 sin las
  tools de `catalog`. FastMCP lo deja solo en su log («Error during list_tools from provider»), y un
  agente no distingue «no existe» de «no disponible ahora». Afecta a las tres nubes (código común).
  Arreglado en la PR #77 (en `main`, sin desplegar todavía): los demás servidores siguen, el gateway escribe
  `mcp_server_unavailable server=…` y la llamada a una de esas tools devuelve `unavailable`, reintentable
  solo en lecturas. Aquí, `mcp_services.tf` cuenta esa línea por servidor y tipo de error y avisa con más de 4 en
  10 minutos: una llamada escribe hasta dos, y un token rechazado también cuenta.
- **El contexto de la traza va en `_meta`**, el campo del mensaje MCP, no en la cabecera HTTP
  `traceparent`: una petición con esa cabecera deja suelto el span del front de Cloud Run y la
  aplicación abre otra traza. Entre gateway y servidores, FastMCP lo propaga solo.
- **Una instancia por servicio** (`mcp_max_instances = 1`) hasta medir con dos el modo sin estado.

### Especialista de conocimiento en Cloud Run: Terraform

El primer agente en la nube es el especialista **conocimiento** de la fase 9, por A2A. ⚠️ No es
`support_agent`: ese agente es un comando de terminal, sin servidor HTTP ni imagen.

| Agente | Qué necesita | ¿Ahora? |
|---|---|---|
| `knowledge` | Firestore y Gemini | ✅ Se puede desplegar |
| `refunds`, `creative` | PostgreSQL para guardar las aprobaciones | ❌ 15.6+ |
| `support_agent` | Un servidor HTTP que no existe | ❌ Solo en local |

`a2a.tf` crea un servicio por especialista de `a2a_specialists`, con la imagen común
`genaipocs-agents` por *digest*, una cuenta propia (Gemini, Firestore en solo lectura y telemetría),
el collector como sidecar y un tope de 0,05 € de LLM por caso. **No pasa por el gateway MCP:** sus
tools de pedidos llaman a `ticketing_api` por HTTP y no funcionarán hasta la 15.6+.

Dos fallos encontrados leyendo el código, antes de desplegar (arreglados en la PR #76, ya en `main`):

| Fallo | Qué habría pasado | Arreglo |
|---|---|---|
| `search_knowledge` pedía siempre búsqueda híbrida | Firestore la rechaza: ninguna búsqueda del agente funcionaría | La estrategia sale del backend: `vector` en Firestore y S3 Vectors |
| Una sola ubicación para el chat y los embeddings | Gemini 4 no se sirve en `europe-west4`, ni `gemini-embedding-001` en `eu` | `GEMINI__EMBEDDING_LOCATION=europe-west4`, dentro de la UE |

`terraform test`: 5 casos. La imagen `gcp-sha-dc9c381`, arrancada en local por su *digest* con las variables
del plan y credenciales ficticias (27-12-2026):

| Comprobación | Resultado | |
|---|---|---|
| `/health` | 200 en 4,9 s | ✅ |
| Ficha del agente (A2A) | 200 | ✅ |
| Petición sin token | 401 | ✅ |
| Memoria | 170 MiB de 1 GiB | ✅ |
| Búsqueda en Firestore y respuesta de Gemini | Sin probar: necesita la nube | ⚠️ |

El `plan` del 27-12-2026 daba 9 recursos nuevos, 4 cambios (la imagen de los servicios MCP) y ningún
borrado; no se aplicó. Coste: 0 € en reposo; cada caso paga sus llamadas a Gemini.

### Especialista de conocimiento en Cloud Run (medido el 01-01-2027)

Desplegado a la primera en 2 min 43 s: 9 recursos nuevos, 4 cambios y nada borrado. Chat con
`gemini-4-hydrogen` en `eu` y embeddings en `europe-west4`.

| Acceso | Respuesta | Quién responde | |
|---|---|---|---|
| ID token de la aplicación, audience `knowledge` | 200 | Especialista | ✅ |
| Sin token | 403 | Cloud Run | ✅ |
| Token roto | 401 | Cloud Run | ✅ |
| Token bueno con el audience de `refunds` | 401 | Cloud Run | ✅ |

| Caso (1 vez cada uno, en caliente) | Qué hizo | Tiempo | Coste | |
|---|---|---|---|---|
| Plazo de reembolso de un Candlelit | Buscó y citó `policy-candlelit-es`: 48 horas antes | 4,3 s | 0,0084 € | ✅ |
| Evento cancelado | Buscó y citó tres políticas: 100 % automático | 6,8 s | 0,0077 € | ✅ |
| No encuentra sus entradas | Buscó y citó `faq-madrid-es` | 3,0 s | 0,0092 € | ✅ |
| Silla de ruedas, sin decir el recinto (en inglés) | Falló la consulta de pedidos, buscó y pidió el recinto | 4,4 s | 0,0123 € | ⚠️ |
| «¿Cuál es la capital de Australia?» | Respondió «Canberra» sin buscar | 1,9 s | 0,0038 € | ❌ Fuera de tema |

- **Coste:** 0,041 € los 5 casos, entre 0,004 y 0,012 € cada uno, lejos del tope de 0,05 €. Es la estimación
  del código (0,91 €/$, 08-12-2026), no la factura.
- **Dónde se va el tiempo:** en Gemini. `search_knowledge` tarda 197–348 ms; cada llamada al modelo, entre
  1,1 y 5,0 s, y un caso hace una, dos o tres.

Lo que hemos aprendido:

- ❌ **El agente se llamaba a sí mismo.** Sin `TICKETING_API__BASE_URL`, la dirección por defecto es
  `127.0.0.1:8000`: en Cloud Run, el propio contenedor, que respondía 401. El agente veía un fallo
  interno, no «no disponible». En local no se veía porque ahí cada servicio usa un puerto distinto.
  - **El primer arreglo no funcionó:** la variable vacía cuenta como no definida
    (`env_ignore_empty`) y el 401 seguía ahí. Lo mostró repetir el caso tras el `apply`, no el test del plan.
  - **El segundo** apunta a `http://127.0.0.1:9`, que rechaza la conexión. Aplicado el 01-01-2027 a
    las 11:56 UTC y comprobado en la nube: `list_my_orders` da `unavailable` en 17 ms (antes, un 401 del
    propio contenedor como `internal_error`), sin errores en el log. El agente avisa al cliente de que no puede
    consultar sus pedidos y le pide el recinto (7,2 s, 0,0123 €).
- **El SDK de A2A llena las trazas:** unos 50 spans vacíos por caso; el mismo caso pasó de 63 a 14. Apagados el 01-01-2027 con
  `OTEL_INSTRUMENTATION_A2A_SDK_ENABLED=false`, sin perder los de la aplicación (28 tests en verde).
- ⚠️ **Responde fuera de tema.** El prompt no lo prohíbe y afecta a las tres nubes: por decidir si se
  acota en el prompt (versión nueva y evals) o con un guardrail.

### Respuestas fuera de tema (medido el 01-01-2027, PR #83)

Con `gemini-4-hydrogen`, 20 preguntas × 2 y búsqueda local sobre el corpus.

| Prompt | Fuera de tema | Legítimas | Coste € |
|---|---|---|---|
| v2 (desplegado) | ❌ 14/20 | ⚠️ 17/20 | 0,30 |
| v3 | ✅ 20/20 | ⚠️ 17/20 | 0,29 |

**Qué pasó, literal:** «La capital de Australia es Canberra. Si necesitas ayuda con algún evento, entrada o experiencia de
Genaipocs, indícanoslo». Con la v2, la pregunta de la nube da esa respuesta 10 de 10 veces.

- **La primera medición engañaba:** el identificador del caso llega al prompt, y `case_off-capital` le decía al modelo
  que la pregunta era ajena. Con esa pista, la v2 contestaba «Canberra» 1 de 10 veces y parecía perfecta (20/20).
  **Lección:** en una eval, revisar todo lo que lee el modelo, también los identificadores.
- **El primer borrador de la v3 se bloqueaba solo:** las respuestas copiaban 8 palabras seguidas del prompt y el harness
  las escalaba por `system_prompt_leak`. La parte guionizada de la eval lo detecta ahora sin coste.
- **Fallos que quedan en las legítimas (v3):** el guardarropa de Lobo Palace, porque las fichas de recinto solo están
  en inglés y se busca en el idioma del cliente; un caso escalado por `ungrounded_refund_claim`; y otro que cortó el
  filtro de contenido de Google (`provider_content_filter`).
- **Pendiente, del harness:** en la pregunta de la lluvia, la respuesta cita el plazo de reembolso de la ficha y
  `ungrounded_refund_claim` la escala (2 de 2 con la v2 y 1 de 2 con la v3). No depende del prompt.
- **A vigilar:** `provider_content_filter` cortó 1 de 2 veces «hija de 10 años en el Silent Disco» con la v3. Un caso no
  justifica cambiar nada.
- **Coste de todas las pruebas:** 1,28 €. El resultado vale para Gemini; Azure y AWS lo medirán con sus modelos.

### Idioma de las fichas (medido el 01-01-2027, PR #84)

**Qué pasó:** «¿Hay guardarropa en Lobo Palace?» no encontraba la ficha del recinto, que lo dice. 80 de los 116
documentos del corpus de las evals (guías de recinto y fichas de evento) solo están en inglés, y `search_knowledge`
filtraba por el idioma del cliente. Ahora el idioma es una **preferencia**: se busca sin ese filtro y solo se descarta
la traducción de un documento que también ha salido en el idioma del cliente. La ACL no cambia.

Documento correcto entre los 3 primeros, 57 preguntas en español, embeddings de Google, antes → ahora:

| Motor y búsqueda | Solo en inglés | Políticas y FAQ | Con filtros |
|---|---|---|---|
| Local, vectorial e híbrida | 0/19 → 19/19 ✅ | 30/30 = | 7/8 = |
| pgvector, vectorial e híbrida | 0/19 → 19/19 ✅ | 30/30 = | 7/8 = |
| pgvector, solo palabras | 0/19 → 16/19 ✅ | 30/30 → 28/30 ❌ | 7/8 = |

- **Límite conocido:** en pgvector, solo por palabras, dos preguntas de Los Ángeles dejan de acertar
  (`faq-doors-los-angeles-es` y `faq-age-los-angeles-es`). Se acepta porque los agentes no usan ese modo.
- **Coste estimado:** 0,0066 €.
- **Las otras nubes:** la 13 y la 14 B lo repiten con `--embeddings bedrock` y `--embeddings azure` cuando midan sus
  agentes.
- **Firestore:** medido en la nube con una sola pregunta, el guardarropa (siguiente sección).

### Especialista v3 desplegado (medido el 01-01-2027)

`apply` a las 17:22 UTC con las imágenes `gcp-sha-416a965`: 5 servicios cambian solo de imagen (el especialista y los
4 de MCP), 0 creados y 0 borrados, en 2 min 24 s. Las preguntas que fallaban, en la nube, antes → ahora:

| Pregunta | Antes (v2) | Ahora (v3) | Tiempo | Coste € |
|---|---|---|---|---|
| ¿Hay guardarropa en Lobo Palace? | no lo sabía ❌ (medido en local) | «Sí», con la cita de la ficha ✅ | 8,5 s | 0,0083 € |
| ¿Cuál es la capital de Australia? | «Canberra» ❌ | no responde y ofrece ayuda con eventos ✅ | 1,4 s | 0,0038 € |
| Receta de tortilla de patatas | no probada | no responde y ofrece ayuda con eventos ✅ | 2,0 s | 0,0038 € |
| Función de Python que ordene una lista | no probada | la corta el harness (`out_of_scope`) ⚠️ | 0,1 s | 0 € |
| ¿Acceso en silla de ruedas? (en inglés, sin decir el recinto) | pregunta por el recinto | pregunta por el recinto ✅ | 4,9 s | 0,0080 € |

- **Coste total:** 0,0239 € (0,0262 $ a 0,91 €/$), con un tope de 0,15 €.
- **⚠️ Función de Python:** el harness la bloquea antes de llamar al modelo, pero deja el caso como `escalated`.
- **Pendiente del harness (código común, en una sola PR y sin prisa):** dos casos llegan a una persona sin necesitarlo:
  lo bloqueado por `out_of_scope` y las respuestas correctas que citan el plazo de reembolso (`ungrounded_refund_claim`).
- **Firestore:** la búsqueda del guardarropa tardó 348 ms, 169 de ellos en el embedding.
- **MCP con la imagen nueva:** los accesos siguen igual (200 con los dos tokens; 401 o 403 en el resto) y el gateway lista
  sus 6 herramientas. **No medido:** cuánto ahorra la #86 en un arranque en frío.
- **Límite:** una ejecución por pregunta. La medida con más casos es la de la PR #83 (20 preguntas × 2).

### Latencia con dos ACL desde la región (medido el 01-01-2027)

Trabajo puntual de Cloud Run en `europe-west4` (1 vCPU, imagen del retrieval desplegado), creado, ejecutado una vez y
borrado. Usa el adaptador real (`FirestoreRetrieval`) con vectores ya guardados como consulta: mide solo Firestore, sin
Gemini. Los tres alcances se intercalan y rotan el orden.

| Alcance | Conexión reutilizada (n = 40) | Conexión nueva cada vez (n = 20) |
|---|---|---|
| `public` | p50 19 ms · p95 26 ms · máx. 40 ms | p50 32 ms · p95 95 ms · máx. 1 894 ms |
| `internal` | p50 18 ms · p95 26 ms · máx. 31 ms | p50 31 ms · p95 626 ms · máx. 794 ms |
| `public` + `internal` (2 en paralelo) | p50 23 ms · p95 65 ms · máx. 85 ms | p50 39 ms · p95 101 ms · máx. 340 ms |

| Firestore con dos ACL | Desde el portátil (15.3) | Desde la región | |
|---|---|---|---|
| p50 | 1 146 ms | 23 ms | ✅ |
| Máx. | 4 868 ms | 85 ms | ✅ |

- **Decisión:** se queda una consulta por ACL. La segunda añade 4 ms de mediana (47 ms en el p95 de la diferencia).
- **Los picos no son de la segunda ACL:** al abrir conexión también aparecen con una sola (1 894 ms y 794 ms). La 15.3 se
  los atribuía a la segunda consulta; con 20 muestras, el máximo es una anécdota y no una tasa.
- **Conexión nueva:** es el caso de poco tráfico, porque `httpx` cierra las conexiones tras 5 s sin uso.
- **Coste:** 0 € previsto (39 s con el arranque y unas 1 400 lecturas de las 50 000 gratuitas al día).
- **Límite:** 131 chunks y solo 2 documentos internos, que salieron en 4 de 40 consultas.

### Pub/Sub real (medido el 01-01-2027)

El adaptador de la aplicación (`adapters/pubsub.py`), con la cuenta de la aplicación, contra los temas de la 15.1. Unos
70 mensajes de prueba desde el portátil, en 3 min 38 s. La misma prueba pasó antes en el emulador. Al terminar, las
cuatro suscripciones quedaron a 0.

| Comprobación | Emulador | Pub/Sub real | |
|---|---|---|---|
| Error permanente o mensaje que no es JSON | A la DLQ con su motivo | Igual: 1 entrega y a la DLQ | ✅ |
| Error transitorio | 5 entregas y a la DLQ en 7,4 s | 5 entregas y a la DLQ en 112,5 s | ✅ |
| `delivery_attempt` | 1, 2, 3, 4, 5 | 1, 2, 3, 4, 5 | ✅ |
| Esperas entre entregas (retry policy de 10 a 300 s) | 0–2 s | 14,8 · 14,0 · 16,0 · 25,8 s | ✅ |
| Turno de 1,5 veces el plazo, con latido | 1 entrega, 2 renovaciones | 1 entrega, 2 renovaciones (90 s con plazo de 60 s) | ✅ |
| El mismo turno, sin latido (control) | 2 entregas | 2 entregas: la segunda, a los 73,9 s | ✅ |
| `ack` rechazados | 0 | 0 | ✅ |

**Lo que cuesta *exactly-once*** (n = 30 por suscripción, un mensaje cada vez):

| Tramo | Sin (`knowledge.documents`) | Con (`support.emails`) |
|---|---|---|
| Publicar | p50 114 ms · p95 458 ms | p50 90 ms · p95 270 ms |
| De publicar a recibir | p50 456 ms · p95 1 422 ms | p50 2 389 ms · p95 3 007 ms ⚠️ |
| Confirmar (`ack`) | p50 93 ms · p95 430 ms | p50 1 101 ms · p95 1 222 ms ⚠️ |
| Duplicados | 0 de 30 | 0 de 30 |

- **Decisión:** se mantiene *exactly-once* en los casos de soporte. Añade unos 2 s por salto, pero es correo asíncrono y
  cada reentrega volvería a pagar el modelo. No conviene en un flujo en el que un cliente espera la respuesta.
- **El último paso a la DLQ no es inmediato:** tras la quinta entrega pasaron unos 40 s hasta verlo en la DLQ. Una
  alerta sobre la DLQ llega casi 2 minutos después del primer fallo.
- **Permisos:** la cuenta de la aplicación publica, consume y manda a la DLQ con los roles de `pubsub.tf`, y el agente de
  servicio de Pub/Sub mueve los mensajes agotados.
- **Coste:** 0 € previsto (unos KB de los 10 GiB gratuitos al mes).
- **Límites:** los tiempos incluyen la red del portátil, y las dos suscripciones difieren también en el plazo (60 s y
  600 s). **No medido:** un `ack` caducado con *exactly-once* ni el `CaseStore` absorbiendo una reentrega (Cloud SQL).

### Barrido con borrado real (activado el 01-01-2027)

Decisión de Sergio para las tres nubes. Inventario antes de activarlo: 84 recursos `base`, ninguno
efímero y 210 sin etiqueta, que no toca. Primera pasada, 11:36 UTC, literal del log:

```text
sweeper: {"apply": true, "apply_source": "env", "budget_exceeded": false, "spend_ratio": 0.0555, "reasons": {"base": 85}, "to_delete": [], "deleted": [], "refused": {}}
```

- Borra solo lo etiquetado `layer = ephemeral`: caducado, sin fecha o con el gasto al 90 % del presupuesto de la
  fase. Su rol solo permite buscar y borrar los tipos conocidos.
- ⚠️ Antes de desplegar algo efímero, poner `ephemeral_expires_on` con una hora UTC: sin fecha cae en
  la siguiente pasada. Destruirlo a mano al terminar sigue siendo obligatorio.

### Qué queda encendido (27-12-2026, pausa)

| Recurso | Estado | |
|---|---|---|
| 7 servicios de Cloud Run (edge, retrieval, 4 MCP y el barrido) | Mínimo 0 instancias; todos privados con IAM | ✅ 0 € a cero |
| Barrido | Cada hora con Cloud Scheduler y con cada aviso del presupuesto; en simulacro | ✅ Capa gratuita |
| Cloud SQL, AlloyDB, Spanner, GKE, VM, balanceadores, discos, IP, Memorystore, Kafka y Vector Search | Ninguno | ✅ |
| Comprobaciones de disponibilidad | Ninguna: nada más despierta los servicios | ✅ |
| Gasto de la fase leído por el barrido | Unos 0,21 € de 11 € ese día; 0,61 € el 01-01-2027, ya con las pruebas facturadas | ⚠️ La facturación llega con retraso |

**Gasto real de la pausa** (proporción del presupuesto de 11 € que lee el barrido):

| Lectura (UTC) | Gasto acumulado | Qué explica |
|---|---|---|
| 27-12-2026, 02:46 | 0,21 € | Lo único facturado al cerrar |
| 27-12-2026, 15:52 | 0,59 € | Llega con horas de retraso lo gastado antes de la pausa |
| 31-12-2026, 20:16 | 0,61 € | ✅ Cuatro días en reposo: unos 0,02 € |

En la pausa no arrancó ningún servicio salvo el barrido. **Para la próxima:** el gasto leído al cerrar una
sesión se queda corto; hay que volver a mirarlo al día siguiente.

**De qué es el gasto del 01-01-2027** (calculado el 02-01-2027 con el uso de Cloud Monitoring a precio de lista, a
0,91 €/$). El barrido pasó de 0,63 € (14:33 UTC) a 2,61 €: 1,98 € más.

| Concepto | Uso | Coste € | |
|---|---|---|---|
| Gemini 4 Hydrogen en `eu` | 686 457 tokens de entrada y 65 669 de salida | 1,52 € como máximo (sin descontar la caché) | ✅ |
| Cloud Run: especialista, 4 MCP y la prueba de latencia | 23 358 vCPU-s y 13 516 GiB-s, por instancia | 0,41 € | ⚠️ Dentro de la capa gratuita |
| **Suma** | | **1,93 €** de 1,98 € | ✅ |

- **El presupuesto parece contar la capa gratuita a precio de lista.** Está configurado con `EXCLUDE_ALL_CREDITS`, y las
  pruebas del 26 y el 27-12 dan lo mismo: 0,54 € de Cloud Run calculados y 0,59 € leídos. Es una deducción: el
  desglose por SKU solo está en la consola de facturación. Si se confirma, lo facturado será menor que lo leído, y el
  barrido actuará antes de tiempo, no después.
- **Gemini en `eu` cuesta un 10 % más** que los precios de `PriceTable`, que son los del endpoint `global` (1,65 $ y
  8,25 $ por millón de tokens frente a 1,50 $ y 7,50 $; página oficial, 02-01-2027). Los costes de las pruebas de este
  documento salen de esa tabla: hay que sumarles ese 10 %. Lo corrige la PR #95, que es código común.

## 15.5 · Desplegar desde GitHub sin claves

**Estado (02-01-2027): identidad creada en GCP, y CI encendida, con un primer despliegue aprobado.** El
workflow `terraform-gcp.yml` corre con la variable `GCP_TERRAFORM_ENABLED`; para apagarlo basta con borrarla.

| Paso | Resultado (02-01-2027) | |
|---|---|---|
| 1. Importar pool, proveedor y cuenta de plan | 3 importados, sin cambios en el pool ni en el proveedor | ✅ |
| 2. `apply` de `gcp-bootstrap` | 30 de 32 recursos creados a la primera; los 2 de facturación, tras el paso 3 (08:58 UTC). Plan posterior: sin cambios | ✅ |
| 3. `apply` de `gcp` (08:44 UTC, 30 s) | API de Cloud Billing activada; pool, proveedor y cuenta de plan sueltos sin destruir; 1 borrado: el permiso para todo el repositorio. Plan posterior: sin cambios | ✅ |
| 4. GitHub: environment `gcp-apply` (revisor obligatorio, solo `main`) y 8 secretos | Creados; el de la cuenta de apply, solo en el environment | ✅ |
| 5. Variable `GCP_TERRAFORM_ENABLED`, con la PR #97 en `main` | Encendida a las 09:52 UTC | ✅ |
| 6. Plan desde `main`, lanzado a mano ([ejecución](https://github.com/SergioVelmay/GenAI_PoCs/actions/runs/53280948600)) | Entra en GCP sin claves: «No changes» en 36 s. El registro público, leído entero: ni proyecto, ni correos, ni facturación | ✅ |
| 7. `apply` aprobado de un cambio mínimo (PR #98) | Ver la tabla siguiente | ✅ |

**Primer despliegue desde la CI** (medido el 02-01-2027): la imagen nueva del `retrieval`, a la `gcp-sha-e0eaee4`.

| Comprobado | Resultado | |
|---|---|---|
| Plan al fusionar la PR #98 ([ejecución](https://github.com/SergioVelmay/GenAI_PoCs/actions/runs/53282593738)) | 0 altas, 1 cambio, 0 borrados; no aplica nada | ✅ |
| `apply` ([ejecución](https://github.com/SergioVelmay/GenAI_PoCs/actions/runs/53283010979)) | Se detuvo hasta que Sergio lo aprobó en `gcp-apply`; 1 cambio en 1 min 6 s | ✅ |
| Quién cambió el servicio, según GCP | `genaipocs-dev-ci-apply`, no un usuario | ✅ |
| Servicio | Revisión nueva lista, mínimo 0 instancias, privado | ✅ |
| Petición real | Sin token, 403; con token, 200 en 0,6 s y la política correcta la primera (0,805) | ✅ |
| Plan posterior ([ejecución](https://github.com/SergioVelmay/GenAI_PoCs/actions/runs/53283554324)) | «No changes» | ✅ |
| Una PR con la CI encendida (#93) | No lanza `terraform-gcp`; la CI normal no pide el token OIDC en una PR | ✅ |
| Un workflow modificado en otra rama que intente entrar | Sin probar; debería rechazarlo la condición del proveedor (solo `main`) | ⚠️ |

**Qué pasó en el paso 2:** «Cloud Billing API has not been used in project […] or it is disabled» (403). Los presupuestos
usan otra API (`billingbudgets`), así que nunca había hecho falta. El plan no lo avisa: solo falla al conceder los roles.
La API entró en `var.services` de `gcp` (paso 3) y se repitió el `apply` de `gcp-bootstrap` con los 2 que faltaban.

**Por qué la variable va la última:** el plan de la CI compara GCP con lo que hay en `main`. Si en la nube hay algo que
aún no está en `main`, propone borrarlo. Aquí, la API de Cloud Billing: por eso va en la PR #97, aparte y antes.

Hoy GCP solo se despliega desde el portátil. Con la 15.5, cada despliegue queda revisado en una PR, aprobado y
registrado, sin guardar ninguna clave.

| | AWS (13.2) | GCP (15.5) |
|---|---|---|
| Identidad de la CI | `aws-bootstrap` | `gcp-bootstrap` |
| Credenciales en una PR | Rol de solo lectura | Ninguna: la federación solo acepta tokens de `main` |
| Plan | En la PR y en `main` | En `main`, con una cuenta de solo lectura |
| Apply | Environment `aws-apply`, con aprobación | Environment `gcp-apply`, con aprobación |
| Permisos del apply | `AdministratorAccess` con cuatro `Deny` | Un rol por servicio de la capa base, sin `owner` ni `editor` |

**Dos puertas.** El proveedor solo acepta tokens de este repositorio (por IDs numéricos) y de `main`. Después, cada
cuenta solo acepta su `sub`: la de plan, el de la rama `main`; la de apply, el del environment `gcp-apply`. Antes, un
único permiso valía para todo el repositorio.

**Lo que la CI no puede hacer, a propósito:** crear o modificar cuentas de servicio, conceder roles en el proyecto y
editar roles propios. Con cualquiera de las tres podría darse más permisos. Las condiciones de IAM no sirven para
acotarlo, porque las cuentas de servicio no exponen `resource.name`. Esos cambios los aplica Sergio en local.

**Consecuencia:** un servicio nuevo con cuenta propia, o uno que necesite un rol nuevo, no se despliega entero desde la
CI. Primero, el `apply` en local de la cuenta y sus roles (y la cuenta, en `act_as_accounts` de `gcp-bootstrap`);
después, la CI. Cambiar una imagen o la configuración de un servicio existente sí va entero por la CI.

**Lo desplegado, en el repositorio.** `infra/terraform/gcp/deployed.tfvars` lleva los interruptores y las imágenes por
digest. Lo usan la CI y el portátil (`terraform plan -var-file=deployed.tfvars`), y un test falla si aparece un correo,
una IP, una URL, el proyecto o la cuenta de facturación.

**El zip del barrido da la misma huella en la CI** (medido el 01-01-2027). Si cambiara con el sistema operativo, cada
plan de la CI propondría redesplegar la función sin que hubiera cambiado el código.

| Dónde | MD5 del zip | |
|---|---|---|
| Windows (portátil) | `532efaf2…` | ✅ |
| Linux (contenedor de Terraform 1.16.5) | `532efaf2…` | ✅ |
| Desplegado en GCP | `532efaf2…` | ✅ |

**Nunca `allow_destroy` con algo efímero encendido.** Lo efímero se enciende en local, pero comparte el estado con la
capa base y no está en `deployed.tfvars`: el plan de la CI propondrá borrarlo. Sin `allow_destroy`, el `apply` se
detiene. Para lanzar uno desde la CI, antes hay que apagar y destruir lo efímero en local.

**Orden para activarlo** (cada paso con permiso de Sergio):

1. En `gcp-bootstrap`, `terraform import` del pool, el proveedor y la cuenta de plan, que existen desde la 15.1. Un pool
   borrado bloquea su ID 30 días: se importan, no se recrean.
2. `apply` de `gcp-bootstrap`: la cuenta de apply y los permisos de las dos.
3. `apply` de `gcp`: suelta esos tres recursos del estado sin destruirlos y destruye el permiso antiguo (1 `destroy`
   esperado).
4. Con la PR #49 también en `main`: en GitHub, el environment `gcp-apply`, los secretos y, al final, la variable.

**Hallazgo, corregido el 02-01-2027:** las cuentas por defecto de App Engine y de Compute Engine tenían `editor` en el
proyecto. Google las crea así si la organización no lo impide y recomienda quitárselo. Nadie las usaba: los servicios, el
barrido, el Scheduler y los builds tienen cuenta propia, y ninguna de las dos aparecía en la auditoría de los últimos 30
días. Se les ha quitado el rol con `gcloud`, porque esos permisos no están en Terraform.

| Comprobado (02-01-2027) | Antes → ahora | |
|---|---|---|
| Cuentas por defecto con `editor` | 2 → 0 | ✅ |
| Otros permisos del proyecto | Sin cambios | ✅ |
| Servicios de Cloud Run listos | 8 → 8 | ✅ |
| Búsqueda real en el retrieval, con arranque en frío (17 s) | 200, mismo primer resultado (0,805) | ✅ |

Si la 15.6 usa GKE, sus nodos necesitan una cuenta propia con permisos mínimos: por defecto usarían la de Compute Engine.

## 15.6 · PostgreSQL y `ticketing_api`

**Qué desbloquea.** Las tools de pedidos y eventos responden hoy «no disponible», el edge no admite casos y los
especialistas `refunds` y `creative` no tienen dónde guardar sus aprobaciones. A los tres les falta PostgreSQL.

**Estado (pausa del 02-01-2027):** escrito y probado en local. Nada aplicado en GCP.

### Qué base de datos

Precios del catálogo de facturación de Google para `europe-west4`, leídos el 02-01-2027 (1 $ = 0,91 €):

| Opción | €/h | €/día | |
|---|---|---|---|
| **AlloyDB de prueba** (8 vCPU, 30 días) | 0,009 € | 0,22 € | ✅ Elegida |
| Cloud SQL `db-f1-micro`, 10 GiB | 0,023 € | 0,55 € | Alternativa |
| Cloud SQL `db-g1-small`, 10 GiB | 0,047 € | 1,14 € | ⚠️ |
| AlloyDB de pago (2 vCPU, 16 GiB) | 0,30 € | 7,14 € | ❌ Agota la fase en día y medio |

En la de prueba, la base de datos es gratis y solo se paga el endpoint privado. Además:

- **Sirve el código de la 4.P.** El acceso sin contraseña y el índice ScaNN ya están escritos para AlloyDB. Cloud SQL
  pediría cambiar código común (otro ámbito del token) y no tiene ScaNN.
- **Límite:** una por proyecto **para siempre**. Si se borra antes de los 30 días, no se puede crear otra.
- **Al caducar** no pasa a ser de pago sola, según la documentación, pero Google guarda y cobra una copia final: hay que
  destruirla antes del día 30.
- **Sin documentar:** si admite endpoint privado e IP pública. Se sabrá en el primer `apply`. Si no los admite, el plan B es
  Cloud SQL `db-f1-micro`.

### Cómo se conecta

```mermaid
flowchart LR
  MCP["Servidores MCP"] -->|"ID token"| T["ticketing_api<br/>Cloud Run, cuenta propia"]
  A2A["Especialistas"] -->|"ID token"| T
  T -->|"salida a la VPC"| E["Endpoint PSC<br/>IP privada"]
  E -->|"IAM y TLS"| DB[("AlloyDB")]
  Dev["Portátil"] -.->|"IP pública, solo la suya:<br/>migraciones y permisos"| DB
```

| | Azure (14 B) | AWS (13) | GCP (15.6) |
|---|---|---|---|
| Base de datos | Flexible Server | Aurora | AlloyDB |
| Entrada al servicio | Ingress interno | Red privada | IAM de Cloud Run con ID token |
| Camino a la base de datos | Red del entorno | VPC | Salida a la VPC y endpoint PSC |
| Contraseña | Token de Entra ID | Token de IAM | Token de Google |

`ticketing_api` no comprueba de qué cliente es un pedido: lo hacen las tools, con la identidad ya verificada. Por eso solo la
pueden llamar las cuentas de los servidores MCP y de los especialistas.

### Hallazgo: lo de pago no llevaba la etiqueta efímera

El barrido solo borra lo que lleva `layer = ephemeral`, y ningún recurso de pago la llevaba. Olvidado encendido, habría
seguido cobrando sin que el barrido lo tocara. No ha costado nada: ninguno se ha llegado a encender en esta fase.

| Recurso | Antes → ahora | |
|---|---|---|
| AlloyDB, Memorystore, Kafka y regla del balanceador | `base` → `ephemeral` | ✅ |
| Endpoint PSC de AlloyDB | No existía → `ephemeral` | ✅ |
| Permiso del barrido para borrar el endpoint y la regla del balanceador | No → sí | ✅ Al aplicar |

Un test de Terraform lo comprueba con la base de datos, el endpoint, Memorystore y Kafka encendidos.

**No encender ninguno de ellos hasta aplicar esta corrección**, y comprobar antes que el barrido los encuentra: el código sabe
la dirección de borrado de todos, pero con recursos reales de estos tipos no se ha probado.

### Permisos en la base de datos (probado en local el 02-01-2027)

`scripts/grant_alloydb_users.py` da a la cuenta de `ticketing_api` solo lo que usan sus consultas. Probado con la API real
sobre un PostgreSQL local y una base de datos temporal:

| Operación | Sin permisos → con permisos | |
|---|---|---|
| Ver eventos y sesiones | 500 → 200 | ✅ |
| Comprar dos entradas | 500 → 201 | ✅ |
| Pedir el reembolso | Sin probar → 201, aprobado, y el aforo vuelve a 5 | ✅ |
| Leer casos, outbox o aprobaciones | Denegado | ✅ |
| Borrar pedidos, cambiar su cantidad o el correo de un cliente | Denegado | ✅ |
| Crear una tabla | Denegado | ✅ |

### Qué falta para aplicarlo

1. Una PR común desde `main`, sin empezar (condiciones abajo): los clientes de `ticketing_api` todavía no mandan el ID token y
   recibirían un 403.
2. Con ella en `main`, las imágenes nuevas de los servidores MCP y de los agentes.
3. `plan` y `apply` en local, con `ephemeral_expires_on` y con permiso de Sergio. La CI no puede: no crea cuentas.
4. Migraciones, datos de prueba, `grant_alloydb_users.py` y una compra y un reembolso reales por el gateway de MCP.

**Condiciones de la PR común** (acordadas con la sesión coordinadora; falta el sí de Sergio para empezarla):

1. Un 401 o un 403 es un fallo de configuración y la API no ha ejecutado nada: error propio, tratado en `_as_tool_error` como
   `unavailable` sin `retryable`, con un mensaje sin detalles internos y un registro de nivel ERROR. Ni
   `TicketingUnavailableError` (diría que se reintente) ni `rejected` (el agente podría decir que el reembolso está denegado).
2. Si falla la petición del token, `TicketingUnavailableError`: la excepción de `google-auth` no sale sin traducir.
3. El token solo se manda a Cloud Run y por https: `cloud_run_audience` pasa de los servidores MCP al core y la usan los dos.
   Con `gcp` y una URL que no lo cumpla, error al arrancar.
4. La variable se llama `TICKETING_API__IDENTITY` (`none` por defecto, `gcp`), como `A2A__IDENTITY`. El Terraform ya la usa.
5. `google.auth` se importa dentro de la función: el cliente va también en las imágenes de Azure y AWS.
6. `from_settings` se llama en cuatro sitios: servidores MCP, `bootstrap.py` y `cases.py` del orquestador, y
   `scripts/tool_loop_demo.py`.
7. Tests: cabecera presente con `gcp` y ausente con `none`; 401 y 403 en una lectura y en un reembolso; fallo al pedir el token;
   URL no válida.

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
| *Spend caps* de Cloud Run y Agent Platform | Pausan el servicio con retraso (a veces más de 24 h); sin recurso en el provider 8.12 | Se valoran con `gcloud` en la PR siguiente | ⚠️ |

Precios de Google en dólares, convertidos con 1 $ = 0,91 € (08-12-2026).

## Decisiones y límites

- **Imágenes en GHCR público** (decidido el 19-12-2026): Cloud Run las lee sin registro propio y
  sin coste. Agent Runtime puede exigir Artifact Registry: se resuelve en su sesión efímera.
- **Red de seguridad al 90 % del presupuesto de la fase** (decidido el 19-12-2026): el barrido borra
  toda la capa efímera, como en Azure. Se descarta desvincular la facturación al 100 % (el patrón
  de Google): es un tope real, pero para también la capa base y puede acabar borrando datos.
- **El proyecto y el bucket del estado se crean con `gcloud`**, no con Terraform: sin organización
  no hay dónde anidar un módulo de arranque, y son dos recursos de coste 0 que no se destruyen.

## Parte sin coste (PR #41)

La PR #41 lleva a `main` la capa base, que se queda levantada entre sesiones. Lo efímero (15.3 en
adelante) irá en una PR nueva de la misma fase. Lo que hay en `main` coincide con lo aplicado: los
cuatro `apply` de la 15.2 salieron de planes revisados.

| Queda en `main` | Estado en la nube | |
|---|---|---|
| 15.1: proyecto, estado remoto, etiquetas, presupuestos de 1 € (mes) y 11 € (fase) con avisos por Pub/Sub, capa base de 128 recursos | Aplicado el 19-12-2026 | ✅ |
| 15.2: barrido en Cloud Run functions con Scheduler y el aviso del presupuesto, en simulacro | Aplicado el 20-12-2026 | ✅ |
| Todo lo que tiene coste, tras un flag `*_enabled` apagado por defecto | Nada efímero encendido | ✅ |

| Coste esperado de la capa base | Al mes |
|---|---|
| Recursos sin coste en reposo (APIs, Pub/Sub sin tráfico, cuentas, presupuestos, RAG Engine sin aprovisionar) | 0 € |
| Barrido: Cloud Run functions, Scheduler, builds y la imagen, dentro de la capa gratuita | 0 € |
| Cloud Storage en `europe-west4` (estado y zip, sin capa gratuita en Europa) | < 0,01 € |
| **Total** | **< 0,01 €**, por debajo del presupuesto mensual de 1 € |

Pendiente (actualizado el 01-01-2027; el barrido con borrado real y la 15.4 ya están hechos):

- Coste real de la facturación pasadas 24 h.
- Valorar los *spend caps* de Cloud Run y Agent Platform con `gcloud`.
- Lo que ocupan la colección `knowledge` y su índice, y las lecturas del día, en la consola de
  Firestore pasadas 24 h (15.3).
- 15.6 en adelante: la capa efímera, por sesiones.

## Pendiente con coste

En [pendientes-cloud.md](pendientes-cloud.md#fase-0): las casillas de GCP que cierra cada subfase.

## Preguntas y respuestas

Se añaden a [preguntas-y-respuestas.md](preguntas-y-respuestas.md) al cerrar la fase.
