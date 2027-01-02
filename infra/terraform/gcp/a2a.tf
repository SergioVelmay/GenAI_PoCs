# Fase 9.G4: especialistas como servicios A2A en Cloud Run, un servicio por subagente (equivale
# a los contenedores del perfil `agents` de docker-compose, a Container Apps en Azure y a AgentCore
# Runtime con protocolo A2A o ECS en AWS).
#
#   Azure                          AWS                              GCP
#   Entra ID: app roles + MI       Cognito client credentials, IAM  ID token de Google (OIDC)
#   audience = api://<app>         audience por resource server     custom audience por servicio
#   rol asignado al llamante       scope del token                  roles/run.invoker + lista
#
# Dos capas de autorización: Cloud Run comprueba el ID token y `roles/run.invoker` ANTES de llegar
# al contenedor (solo la cuenta del orquestador), y el especialista lo vuelve a verificar contra el
# JWKS de Google (`A2A__IDENTITY=gcp`: `aud` propio y `email` en `A2A__ALLOWED_CALLERS`). El
# token viaja en `Authorization`: con `X-Serverless-Authorization`, Cloud Run le quita la firma.
#
# Coste: 0 € en reposo (escala a cero); cada caso son una o varias llamadas a Gemini. Sin `a2a_image`
# no se crea nada.
#
# Qué necesita cada uno (15.4): `knowledge` responde con la base de conocimiento (Firestore, 0 €).
# `refunds` y `creative` guardan aprobaciones en PostgreSQL: llegan después de la base de datos de la
# 15.6 (AlloyDB, vector_db.tf). Hasta entonces, `a2a_specialists = ["knowledge"]`. Las tools de
# pedidos llaman a `ticketing_api` (ticketing.tf).

locals {
  a2a_specialists = var.a2a_enabled && var.a2a_image != "" ? var.a2a_specialists : toset([])
  # Los que buscan en la base de conocimiento (el Creativo no la carga).
  a2a_knowledge = var.firestore_enabled ? setsubtract(local.a2a_specialists, ["creative"]) : toset([])
  # Gemini 4 no se sirve en regiones sueltas y `gemini-embedding-001` no se sirve en `eu` (404,
  # medido el 26-12-2026): el chat va a la multirregión y los embeddings, a la región.
  a2a_gemini_env = {
    GEMINI__LOCATION           = var.gemini_location
    GEMINI__EMBEDDING_LOCATION = var.region
  }
  # URL determinista de Cloud Run: la Agent Card la anuncia y el orquestador la usa (A2A__URLS).
  a2a_urls = { for s in local.a2a_specialists : s => "https://${local.name}-a2a-${s}-${data.google_project.current.number}.${var.region}.run.app" }
}

# Una identidad por especialista: mínimo privilegio y trazas de auditoría separadas.
resource "google_service_account" "a2a" {
  for_each = local.a2a_specialists

  account_id   = "${local.name}-a2a-${each.key}"
  display_name = "Genaipocs ${var.environment}: especialista ${each.key} (A2A)"
  description  = "Identidad del contenedor A2A del especialista ${each.key} (9.G4)."

  depends_on = [google_project_service.enabled]
}

# Gemini (LLM_PROVIDER=gcp). El resto de permisos (Cloud SQL, retrieval) llegan en la fase 15.
resource "google_project_iam_member" "a2a_agent_platform" {
  for_each = local.a2a_specialists

  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = google_service_account.a2a[each.key].member
}

# Solo lectura de Firestore: la ingesta la hace la aplicación.
resource "google_project_iam_member" "a2a_firestore" {
  for_each = local.a2a_knowledge

  project = var.project_id
  role    = "roles/datastore.viewer"
  member  = google_service_account.a2a[each.key].member
}

resource "google_project_iam_member" "a2a_telemetry_writer" {
  for_each = var.observability_enabled ? local.a2a_specialists : toset([])

  project = var.project_id
  role    = "roles/telemetry.writer"
  member  = google_service_account.a2a[each.key].member
}

resource "google_project_iam_member" "a2a_metric_writer" {
  for_each = var.observability_enabled ? local.a2a_specialists : toset([])

  project = var.project_id
  role    = "roles/monitoring.metricWriter"
  member  = google_service_account.a2a[each.key].member
}

resource "google_cloud_run_v2_service" "a2a" {
  for_each = local.a2a_specialists

  name     = "${local.name}-a2a-${each.key}"
  location = var.region
  labels   = merge(local.labels, { specialist = each.key })

  # Público en red pero con IAM: sin `roles/run.invoker`, 403 antes de llegar al contenedor. En
  # la fase 15, INGRESS_TRAFFIC_INTERNAL_ONLY con el orquestador en la misma VPC.
  ingress              = "INGRESS_TRAFFIC_ALL"
  invoker_iam_disabled = false
  # El audience que pide el orquestador (A2A__AUDIENCE_TEMPLATE), además de la URL run.app.
  custom_audiences    = ["api://genaipocs-agents/${each.key}"]
  deletion_protection = false

  template {
    service_account                  = google_service_account.a2a[each.key].email
    max_instance_request_concurrency = 4 # Cada caso es una o varias llamadas al LLM.
    timeout                          = "300s"

    scaling {
      min_instance_count = 0
      max_instance_count = var.a2a_max_instances
    }

    containers {
      name  = "agent"
      image = var.a2a_image
      # El ENTRYPOINT del Dockerfile ya trae `orchestrator.serve --host 0.0.0.0 --port 8000`.
      args       = [each.key, "--public-url", local.a2a_urls[each.key]]
      depends_on = var.observability_enabled ? ["collector"] : []

      ports {
        container_port = 8000
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "1Gi"
        }
        cpu_idle          = var.services_cpu_idle
        startup_cpu_boost = true
      }

      dynamic "env" {
        for_each = merge(
          local.service_telemetry_env,
          contains(local.a2a_knowledge, each.key) ? local.firestore_retrieval_env : {},
          local.a2a_gemini_env, # Después: el retrieval pone GEMINI__LOCATION en la región.
          {
            TELEMETRY__SERVICE_NAME             = "genaipocs-a2a-${each.key}"
            ENVIRONMENT                         = var.environment
            GCP__PROJECT                        = var.project_id
            GCP__REGION                         = var.region
            LLM_PROVIDER                        = "gcp"
            A2A__IDENTITY                       = "gcp"
            A2A__ALLOWED_CALLERS                = jsonencode([google_service_account.app.email])
            GUARDRAILS__CONVERSATION_BUDGET_EUR = tostring(var.a2a_conversation_budget_eur)
            # Sin dirección, la de por defecto (127.0.0.1:8000) es este mismo contenedor: el agente se
            # llamaba a sí mismo y recibía un 401 (medido el 01-01-2027). Vacía no vale: la
            # configuración ignora las variables vacías. El puerto 9 rechaza la conexión, y la tool
            # responde "no disponible". Con ticketing_api desplegado, local.ticketing_client_env la pisa.
            TICKETING_API__BASE_URL = "http://127.0.0.1:9"
            # El SDK de A2A añade unos 50 spans vacíos por caso; los de la aplicación no cambian.
            OTEL_INSTRUMENTATION_A2A_SDK_ENABLED = "false"
          },
          local.ticketing_client_env,
        )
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
        period_seconds    = 3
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
          cpu_idle = var.services_cpu_idle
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

        startup_probe {
          http_get {
            path = "/"
            port = 13133
          }
          period_seconds    = 2
          failure_threshold = 15
        }
      }
    }
  }

  depends_on = [google_project_iam_member.a2a_agent_platform, google_project_iam_member.a2a_firestore]
}

# Solo el orquestador (la cuenta de la aplicación) invoca a los especialistas.
resource "google_cloud_run_v2_service_iam_member" "a2a_invoker" {
  for_each = local.a2a_specialists

  name     = google_cloud_run_v2_service.a2a[each.key].name
  location = var.region
  role     = "roles/run.invoker"
  member   = google_service_account.app.member
}
