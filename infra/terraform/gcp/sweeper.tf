# Fase 15.2: red de seguridad de costes en GCP. El mismo barrido que la Function App de Azure
# (14 A.9), en Cloud Run functions desplegada desde el código fuente:
#
#   Azure (14 A.9)                     GCP (15.2)
#   Function App con temporizador      Cloud Scheduler (cada hora) → POST /run
#   Presupuesto consultado por ARM     Aviso del presupuesto (Pub/Sub, push) → POST /pubsub
#   Identidad gestionada + roles       Cuenta de servicio + rol propio (buscar y borrar por tipo)
#   Zip desplegado en la Function App  Zip en Cloud Storage → Cloud Build → Artifact Registry
#
# Capa base: no cobra en reposo (escala a cero) y nunca se borra a sí misma (`layer = base`).
# Coste: dentro de la capa gratuita por cuenta de facturación (Cloud Run, 1 de los 3 trabajos de
# Scheduler, 2500 min de Cloud Build al mes, 0,5 GiB de Artifact Registry); medido en
# docs/fase-15-gcp.md. Desactivado por defecto (sweeper_enabled) para la CI y terraform test.

locals {
  sweeper     = var.sweeper_enabled ? 1 : 0
  sweeper_src = "${path.module}/../../../services/cloud_sweeper"

  # Solo el núcleo común y lo de GCP: con `*.py`, el aws.py de otra fase cambiaba la huella del zip
  # y obligaba a redesplegar sin cambio propio (lección de la 13.3). Un test comprueba que la lista
  # es justo lo que importan main.py y sus módulos (test_sweeper_gcp_zip.py).
  sweeper_modules = [
    "__init__.py",
    "config.py",
    "gcp.py",
    "gcp_http.py",
    "policy.py",
    "ports.py",
    "runner.py",
    "sweep.py",
  ]

  # Lo que el barrido sabe borrar (la tabla de cloud_sweeper/gcp.py) y nada más: sin `editor`.
  # Ningún permiso sobre el proyecto, la facturación ni IAM.
  sweeper_permissions = [
    "cloudasset.assets.searchAllResources",
    "aiplatform.indexEndpoints.delete",
    "aiplatform.indexes.delete",
    "aiplatform.ragCorpora.delete",
    "aiplatform.reasoningEngines.delete",
    "alloydb.clusters.delete",
    "alloydb.instances.delete",
    "artifactregistry.repositories.delete",
    "cloudfunctions.functions.delete",
    "cloudscheduler.jobs.delete",
    "cloudsql.instances.delete",
    "compute.forwardingRules.delete",
    "compute.forwardingRules.pscDelete",
    "compute.globalForwardingRules.delete",
    "compute.instances.delete",
    "container.clusters.delete",
    "datastore.databases.delete",
    "discoveryengine.collections.delete",
    "discoveryengine.dataStores.delete",
    "discoveryengine.engines.delete",
    "eventarc.triggers.delete",
    "managedkafka.clusters.delete",
    "memorystore.instances.delete",
    "pubsub.subscriptions.delete",
    "pubsub.topics.delete",
    "redis.instances.delete",
    "run.jobs.delete",
    "run.services.delete",
    "secretmanager.secrets.delete",
    "storage.buckets.delete",
    "workflows.workflows.delete",
  ]
}

# ---------- Identidades ----------

resource "google_service_account" "sweeper" {
  count = local.sweeper

  account_id   = "${local.name}-sweeper"
  display_name = "Genaipocs ${var.environment}: barrido de costes"
  description  = "Cloud Run functions del barrido (15.2): busca por etiquetas y borra la capa efímera."

  depends_on = [google_project_service.enabled]
}

resource "google_project_iam_custom_role" "sweeper" {
  count = local.sweeper

  role_id     = "cloudSweeper"
  title       = "Genaipocs: barrido de costes"
  description = "Buscar recursos por etiquetas y borrar los tipos que conoce cloud_sweeper/gcp.py (15.2)."
  permissions = local.sweeper_permissions

  depends_on = [google_project_service.enabled]
}

resource "google_project_iam_member" "sweeper" {
  count = local.sweeper

  project = var.project_id
  role    = google_project_iam_custom_role.sweeper[0].name
  member  = google_service_account.sweeper[0].member
}

# Cloud Build construye la imagen con una cuenta propia: la de Compute por defecto ya no recibe
# permisos en los proyectos nuevos, y así la construcción no puede tocar nada más.
resource "google_service_account" "sweeper_build" {
  count = local.sweeper

  account_id   = "${local.name}-sweeper-build"
  display_name = "Genaipocs ${var.environment}: construcción del barrido"
  description  = "Cloud Build del barrido (15.2): lee el zip, escribe la imagen y sus logs."

  depends_on = [google_project_service.enabled]
}

resource "google_project_iam_member" "sweeper_build_logs" {
  count = local.sweeper

  project = var.project_id
  role    = "roles/logging.logWriter"
  member  = google_service_account.sweeper_build[0].member
}

# Cloud Run functions copia el zip a su propio bucket (gcf-v2-sources-<número>-<región>, lo crea
# el servicio en el primer despliegue) y el build lo lee de ahí: lectura solo en ese bucket, con
# una condición sobre el prefijo para no depender de que ya exista (medido en la 15.2).
resource "google_project_iam_member" "sweeper_build_gcf_sources" {
  count = local.sweeper

  project = var.project_id
  role    = "roles/storage.objectViewer"
  member  = google_service_account.sweeper_build[0].member

  condition {
    title       = "gcf-v2-sources"
    description = "Solo el bucket de fuentes de Cloud Run functions"
    expression  = "resource.name.startsWith(\"projects/_/buckets/gcf-v2-sources-${data.google_project.current.number}-${var.region}\")"
  }
}

# ---------- Código fuente e imagen ----------

resource "google_storage_bucket" "sweeper_source" {
  count = local.sweeper

  name                        = "${var.project_id}-sweeper-src"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true

  depends_on = [google_project_service.enabled]
}

resource "google_storage_bucket_iam_member" "sweeper_build_source" {
  count = local.sweeper

  bucket = google_storage_bucket.sweeper_source[0].name
  role   = "roles/storage.objectViewer"
  member = google_service_account.sweeper_build[0].member
}

# El zip lleva solo lo que ejecuta la función: la entrada, el paquete y sus dependencias.
data "archive_file" "sweeper" {
  count = local.sweeper

  type        = "zip"
  output_path = "${path.module}/.terraform/sweeper-gcp.zip"

  source {
    content  = file("${local.sweeper_src}/gcp/main.py")
    filename = "main.py"
  }
  source {
    content  = file("${local.sweeper_src}/gcp/requirements.txt")
    filename = "requirements.txt"
  }
  dynamic "source" {
    for_each = toset(local.sweeper_modules)
    content {
      content  = file("${local.sweeper_src}/src/cloud_sweeper/${source.value}")
      filename = "cloud_sweeper/${source.value}"
    }
  }
}

# El hash en el nombre: un cambio en el código es un objeto nuevo y Cloud Build vuelve a construir.
resource "google_storage_bucket_object" "sweeper_source" {
  count = local.sweeper

  name   = "sweeper-${data.archive_file.sweeper[0].output_md5}.zip"
  bucket = google_storage_bucket.sweeper_source[0].name
  source = data.archive_file.sweeper[0].output_path
}

# Repositorio propio en lugar de `gcf-artifacts`: así se gestiona aquí y se limpia solo (cada
# despliegue deja una imagen y la capa gratuita es de 0,5 GiB por cuenta de facturación).
resource "google_artifact_registry_repository" "sweeper" {
  count = local.sweeper

  repository_id          = "${local.name}-sweeper"
  location               = var.region
  format                 = "DOCKER"
  description            = "Imágenes de Cloud Run functions del barrido (15.2)."
  cleanup_policy_dry_run = false

  cleanup_policies {
    id     = "conservar-2"
    action = "KEEP"
    most_recent_versions {
      keep_count = 2
    }
  }
  cleanup_policies {
    id     = "borrar-antiguas"
    action = "DELETE"
    condition {
      tag_state  = "ANY"
      older_than = "86400s"
    }
  }

  depends_on = [google_project_service.enabled]
}

resource "google_artifact_registry_repository_iam_member" "sweeper_build_images" {
  count = local.sweeper

  location   = var.region
  repository = google_artifact_registry_repository.sweeper[0].name
  role       = "roles/artifactregistry.writer"
  member     = google_service_account.sweeper_build[0].member
}

# ---------- Función ----------

resource "google_cloudfunctions2_function" "sweeper" {
  count = local.sweeper

  name        = "${local.name}-sweeper"
  location    = var.region
  description = "Barrido de costes (15.2): borra lo efímero caducado o todo al ${var.sweeper_kill_ratio * 100} % del presupuesto de la fase."

  build_config {
    runtime           = "python312"
    entry_point       = "sweeper"
    service_account   = google_service_account.sweeper_build[0].id
    docker_repository = google_artifact_registry_repository.sweeper[0].id

    source {
      storage_source {
        bucket = google_storage_bucket.sweeper_source[0].name
        object = google_storage_bucket_object.sweeper_source[0].name
      }
    }
  }

  service_config {
    min_instance_count = 0
    max_instance_count = 1 # dos pasadas a la vez se pisarían los borrados
    available_memory   = "256M"
    # Con borrados, hasta 3 pasadas con 60 s de espera entre ellas; por debajo del plazo de Pub/Sub.
    timeout_seconds                = 540
    service_account_email          = google_service_account.sweeper[0].email
    ingress_settings               = "ALLOW_ALL" # Scheduler y Pub/Sub llegan por Internet, con OIDC
    all_traffic_on_latest_revision = true

    environment_variables = {
      SWEEPER__CLOUD           = "gcp"
      SWEEPER__GCP_PROJECT     = var.project_id
      SWEEPER__GCP_BUDGET_NAME = "${local.name}-phase"
      SWEEPER__KILL_RATIO      = tostring(var.sweeper_kill_ratio)
      # Simulacro hasta que se active a propósito (sweeper_apply = true).
      SWEEPER__APPLY = tostring(var.sweeper_apply)
    }
  }

  depends_on = [time_sleep.sweeper_build_iam]
}

# Los permisos de IAM tardan en propagarse: con el build lanzado 10 s después de conceder la
# lectura, el paso "fetch" falló con "Access to bucket gcf-v2-sources-... denied" (medido en la
# 15.2). La espera solo corre cuando cambia algún permiso del build, no en cada apply.
resource "time_sleep" "sweeper_build_iam" {
  count = local.sweeper

  create_duration = "120s"
  triggers = {
    logs    = google_project_iam_member.sweeper_build_logs[0].id
    gcf     = google_project_iam_member.sweeper_build_gcf_sources[0].id
    sources = google_storage_bucket_iam_member.sweeper_build_source[0].id
    images  = google_artifact_registry_repository_iam_member.sweeper_build_images[0].id
  }
}

# Sin acceso público: solo la cuenta del barrido puede llamarla (Scheduler y Pub/Sub la usan).
resource "google_cloud_run_v2_service_iam_member" "sweeper_invoker" {
  count = local.sweeper

  location = var.region
  name     = google_cloudfunctions2_function.sweeper[0].name
  role     = "roles/run.invoker"
  member   = google_service_account.sweeper[0].member
}

# ---------- Disparadores ----------

resource "google_cloud_scheduler_job" "sweeper" {
  count = local.sweeper

  name             = "${local.name}-sweeper"
  region           = var.region
  description      = "Barrido de lo efímero caducado (15.2)."
  schedule         = var.sweeper_schedule
  time_zone        = "Etc/UTC"
  attempt_deadline = "600s"

  retry_config {
    retry_count = 1
  }

  http_target {
    http_method = "POST"
    uri         = "${google_cloudfunctions2_function.sweeper[0].service_config[0].uri}/run"

    oidc_token {
      service_account_email = google_service_account.sweeper[0].email
      audience              = google_cloudfunctions2_function.sweeper[0].service_config[0].uri
    }
  }

  depends_on = [google_cloud_run_v2_service_iam_member.sweeper_invoker]
}

# Cada aviso del presupuesto (varias veces al día) llega a la función con el gasto del periodo.
resource "google_pubsub_subscription" "sweeper_budget" {
  count = local.sweeper

  name                       = "${local.name}-sweeper-budget"
  topic                      = google_pubsub_topic.budget_alerts.id
  ack_deadline_seconds       = 600
  message_retention_duration = "86400s" # un aviso de ayer ya no describe el gasto de hoy

  expiration_policy {
    ttl = "" # sin tráfico durante semanas no debe desaparecer
  }

  retry_policy {
    minimum_backoff = "60s"
    maximum_backoff = "600s"
  }

  push_config {
    push_endpoint = "${google_cloudfunctions2_function.sweeper[0].service_config[0].uri}/pubsub"

    oidc_token {
      service_account_email = google_service_account.sweeper[0].email
      audience              = google_cloudfunctions2_function.sweeper[0].service_config[0].uri
    }
  }

  depends_on = [google_cloud_run_v2_service_iam_member.sweeper_invoker]
}
