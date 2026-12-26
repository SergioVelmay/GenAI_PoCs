# Fase 15.4: servicios de la aplicación en Cloud Run, con las imágenes comunes de GHCR (variante
# `gcp-`, firmadas en la CI) fijadas por digest. Se empieza por el retrieval sobre Firestore (15.3).
#
#   Azure                              AWS                               GCP
#   Container Apps (escala a cero)     ECS Fargate / App Runner          Cloud Run (escala a cero)
#   Imagen de GHCR por digest          Imagen de GHCR (ECR si lo exige)  Imagen de GHCR por digest
#   Managed Identity                   Rol de tarea (IAM)                Cuenta de servicio adjunta
#   Sidecar del collector (ACA)        Sidecar ADOT en la tarea          Sidecar del collector
#
# Imágenes (criterio de la coordinación para las tres nubes, 26-12-2026): cada servicio lee GHCR
# directamente y por digest; solo hay registro propio donde el servicio lo exige. Cloud Run admite
# imágenes públicas de GHCR y las guarda en caché hasta 1 h; Google recomienda un repositorio remoto
# de Artifact Registry por disponibilidad, pero en un laboratorio pesan más su almacenamiento y su
# limpieza. El collector también sale de GHCR (el contrib oficial, mismo digest que en Docker Hub):
# Cloud Run rechaza un servicio que mezcla imágenes de ghcr.io con las de otro registro (15.4).
#
# Observabilidad desde el primer cómputo: con `observability_enabled`, cada servicio lleva el
# collector de infra/otel/collector-gcp.yaml como sidecar (la configuración viaja en una variable
# de entorno: `--config=env:`, sin Secret Manager) y la aplicación le manda OTLP a 127.0.0.1:4318.
#
# Coste: pago por petición (`cpu_idle`: CPU solo mientras hay peticiones) y escala a cero, así que
# 0 € en reposo: es capa base. La capa gratuita de Cloud Run (180.000 vCPU-s, 360.000 GiB-s y 2 M de
# peticiones al mes) cubre las pruebas. Ojo: con `cpu_idle`, el collector también se queda sin CPU
# entre peticiones; lo que tenga en cola sale con la siguiente petición o al apagarse la instancia.

locals {
  retrieval = var.retrieval_enabled && var.retrieval_image != "" ? 1 : 0
  # La configuración del collector, tal cual, para el sidecar.
  collector_config = file("${path.module}/../../otel/collector-gcp.yaml")
  # Variables comunes de telemetría de los servicios (TelemetrySettings).
  service_telemetry_env = var.observability_enabled ? {
    TELEMETRY__EXPORTER      = "otlp"
    TELEMETRY__OTLP_ENDPOINT = "http://127.0.0.1:4318"
    TELEMETRY__LOG_FORMAT    = "gcp"
    } : {
    TELEMETRY__EXPORTER   = "none"
    TELEMETRY__LOG_FORMAT = "gcp"
  }
}

resource "google_cloud_run_v2_service" "retrieval" {
  count = local.retrieval

  name     = "${local.name}-retrieval"
  location = var.region
  labels   = merge(local.labels, { service = "retrieval" })

  # Público en red pero con IAM: sin `roles/run.invoker` (o `run.routes.invoke`), 403 antes de
  # llegar al contenedor. Lo llaman la cuenta de la aplicación (agentes y edge) y quien administra
  # el proyecto, para las pruebas con su ID token.
  ingress              = "INGRESS_TRAFFIC_ALL"
  invoker_iam_disabled = false
  deletion_protection  = false

  template {
    service_account                  = google_service_account.app.email
    max_instance_request_concurrency = 20
    timeout                          = "60s"

    scaling {
      min_instance_count = 0
      max_instance_count = var.services_max_instances
    }

    containers {
      name  = "retrieval"
      image = var.retrieval_image
      # El ENTRYPOINT del Dockerfile ya arranca uvicorn en el 8000.
      depends_on = var.observability_enabled ? ["collector"] : []

      ports {
        container_port = 8000
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "1Gi"
        }
        cpu_idle          = true
        startup_cpu_boost = true # Arranque en frío más corto sin pagar CPU fuera de él.
      }

      dynamic "env" {
        for_each = merge(local.service_telemetry_env, {
          TELEMETRY__SERVICE_NAME = "genaipocs-retrieval"
          ENVIRONMENT             = var.environment
          # Retrieval sobre Firestore (15.3) con los embeddings de Gemini: los mismos que en la
          # ingesta, si no los vectores no son comparables. En la región y no en `eu` (el valor
          # por defecto desde la S.6): la multirregión `eu` no sirve `gemini-embedding-001` (404
          # NOT_FOUND, medido el 26-12-2026); europe-west4 mantiene los datos en la UE.
          RETRIEVAL__BACKEND        = "gcp_firestore"
          RETRIEVAL__EMBEDDINGS     = "gcp"
          GCP__PROJECT              = var.project_id
          GCP__REGION               = var.region
          GEMINI__LOCATION          = var.region
          GCP_FIRESTORE__DATABASE   = google_firestore_database.default[0].name
          GCP_FIRESTORE__COLLECTION = local.firestore_collection
        })
        content {
          name  = env.key
          value = env.value
        }
      }

      startup_probe {
        http_get {
          path = "/health"
          port = 8000
        }
        period_seconds    = 2
        failure_threshold = 30
      }
    }

    dynamic "containers" {
      for_each = var.observability_enabled ? [1] : []
      content {
        name  = "collector"
        image = var.collector_image
        args  = ["--config=env:OTELCOL_CONFIG"]

        resources {
          limits = {
            cpu    = "1"
            memory = "512Mi"
          }
          cpu_idle = true
        }

        env {
          name  = "OTELCOL_CONFIG"
          value = local.collector_config
        }
        env {
          name  = "GOOGLE_CLOUD_PROJECT"
          value = var.project_id
        }
        env {
          name  = "ENVIRONMENT"
          value = var.environment
        }

        # Cloud Run arranca el retrieval cuando el collector responde en su health check.
        startup_probe {
          http_get {
            path = "/"
            port = 13133
          }
          period_seconds    = 2
          failure_threshold = 30
        }
      }
    }
  }

  lifecycle {
    precondition {
      condition     = var.firestore_enabled
      error_message = "El retrieval de la 15.4 busca en Firestore: necesita firestore_enabled = true."
    }
  }

  depends_on = [
    google_project_iam_member.app_firestore,
    google_project_iam_member.app_agent_platform,
    google_project_iam_member.app_telemetry_writer,
    google_project_iam_member.app_metric_writer,
  ]
}

# Los agentes y el edge (cuenta de la aplicación) llaman al retrieval.
resource "google_cloud_run_v2_service_iam_member" "retrieval_invoker" {
  count = local.retrieval

  name     = google_cloud_run_v2_service.retrieval[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = google_service_account.app.member
}
