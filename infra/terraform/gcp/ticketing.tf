# Fase 15.6: ticketing_api (catálogo, disponibilidad, pedidos y reembolsos) en Cloud Run sobre AlloyDB.
# Es el backend que llaman las tools de los servidores MCP y de los agentes: el LLM pide, y el que
# decide y escribe es este servicio.
#
#   Azure                            AWS                               GCP
#   Container Apps, ingress interno  ECS detrás de la red privada      Cloud Run privado con IAM
#   Flexible Server + Entra ID       Aurora + IAM de RDS               AlloyDB + IAM
#   red del entorno                  VPC y grupo de seguridad          Direct VPC egress + endpoint PSC
#
# Quién entra: solo las identidades de los servidores MCP y de los especialistas (`run.invoker`), con
# su ID token de Google (`TICKETING_API__IDENTITY=gcp`). Sin él, 403 y el contenedor ni arranca. La API no
# comprueba de qué cliente es un pedido: eso lo hacen las tools con la identidad verificada, y por eso
# nadie más puede llamarla.
#
# A la base de datos entra con su propia cuenta y el token como contraseña, con TLS. Terraform no
# ejecuta SQL: tras el `apply`, migraciones, datos y `scripts/grant_alloydb_users.py`, que le da solo
# las tablas que usa.
#
# Coste: 0 € en reposo (escala a cero), así que es capa base; lo que cobra es AlloyDB y su endpoint.
# Sin la base de datos no tiene sentido: la precondición lo impide.

locals {
  ticketing = var.ticketing_enabled && var.ticketing_image != "" ? 1 : 0
  # URL determinista: se conoce antes de crear el servicio y es el audience del ID token.
  ticketing_url = "https://${local.name}-ticketing-${data.google_project.current.number}.${var.region}.run.app"

  # Lo que necesitan los clientes (servidores MCP y especialistas). Primera llamada, hasta 30 s: el
  # servicio arranca en frío y abre su primera conexión.
  ticketing_client_env = (
    var.ticketing_api_url != "" ? { TICKETING_API__BASE_URL = var.ticketing_api_url } :
    local.ticketing == 1 ? {
      TICKETING_API__BASE_URL  = local.ticketing_url
      TICKETING_API__IDENTITY  = "gcp"
      TICKETING_API__TIMEOUT_S = "30"
    } : {}
  )

  # Claves fijas: los correos de las cuentas no se conocen en el plan de un proyecto nuevo.
  ticketing_callers = local.ticketing == 1 ? merge(
    { for s in local.mcp_servers : "mcp-${s}" => google_service_account.mcp_servers[s].member },
    { for s in local.a2a_specialists : "a2a-${s}" => google_service_account.a2a[s].member },
  ) : {}
}

resource "google_service_account" "ticketing" {
  count = local.ticketing

  account_id   = "${local.name}-ticketing"
  display_name = "Genaipocs ${var.environment}: ticketing_api"
  description  = "Identidad de ticketing_api en Cloud Run (15.6): AlloyDB y telemetría."

  depends_on = [google_project_service.enabled]
}

# Entrar en AlloyDB con IAM (databaseUser) y consumir su API; los GRANT van aparte, en SQL.
resource "google_project_iam_member" "ticketing" {
  for_each = local.ticketing == 1 ? toset(concat(
    ["roles/alloydb.databaseUser", "roles/serviceusage.serviceUsageConsumer"],
    var.observability_enabled ? ["roles/telemetry.writer", "roles/monitoring.metricWriter"] : [],
  )) : toset([])

  project = var.project_id
  role    = each.value
  member  = google_service_account.ticketing[0].member
}

# Sin roles de base de datos: no puede leer nada hasta grant_alloydb_users.py.
resource "google_alloydb_user" "ticketing" {
  count = var.vector_db_enabled ? local.ticketing : 0

  cluster   = google_alloydb_cluster.vector_db[0].name
  user_id   = trimsuffix(google_service_account.ticketing[0].email, ".gserviceaccount.com")
  user_type = "ALLOYDB_IAM_USER"

  depends_on = [google_alloydb_instance.vector_db]
}

resource "google_cloud_run_v2_service" "ticketing" {
  count = local.ticketing

  name     = "${local.name}-ticketing"
  location = var.region
  labels   = merge(local.labels, { service = "ticketing" })

  ingress              = "INGRESS_TRAFFIC_ALL"
  invoker_iam_disabled = false
  deletion_protection  = false

  template {
    service_account                  = google_service_account.ticketing[0].email
    max_instance_request_concurrency = 20 # Por encima de las 15 conexiones del pool, esperan.
    timeout                          = "60s"

    scaling {
      min_instance_count = 0
      max_instance_count = var.services_max_instances
    }

    # Solo el tráfico privado (AlloyDB) va por la VPC; las API de Google, por la salida normal.
    dynamic "vpc_access" {
      for_each = google_compute_subnetwork.scale
      content {
        egress = "PRIVATE_RANGES_ONLY"
        network_interfaces {
          network    = google_compute_network.scale[0].id
          subnetwork = vpc_access.value.id
        }
      }
    }

    containers {
      name  = "ticketing"
      image = var.ticketing_image
      # El ENTRYPOINT del Dockerfile ya arranca uvicorn en el 8000.
      depends_on = var.observability_enabled ? ["collector"] : []

      ports {
        container_port = 8000
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
        cpu_idle          = var.services_cpu_idle
        startup_cpu_boost = true
      }

      dynamic "env" {
        for_each = merge(local.service_telemetry_env, {
          TELEMETRY__SERVICE_NAME = "genaipocs-ticketing"
          ENVIRONMENT             = var.environment
          GCP__PROJECT            = var.project_id
          GCP__REGION             = var.region
          POSTGRES__HOST          = one(google_compute_address.vector_db[*].address)
          POSTGRES__USER          = one(google_alloydb_user.ticketing[*].user_id)
          POSTGRES__DATABASE      = "postgres"
          POSTGRES__AUTH          = "gcp"
          POSTGRES__SSL           = "require"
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
          failure_threshold = 30
        }
      }
    }
  }

  lifecycle {
    precondition {
      condition     = var.vector_db_enabled && var.services_vpc_enabled
      error_message = "ticketing_api guarda en AlloyDB y llega por la VPC: necesita vector_db_enabled y services_vpc_enabled."
    }
  }

  depends_on = [
    google_compute_forwarding_rule.vector_db,
    google_project_iam_member.ticketing,
  ]
}

resource "google_cloud_run_v2_service_iam_member" "ticketing_invoker" {
  for_each = local.ticketing_callers

  name     = google_cloud_run_v2_service.ticketing[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = each.value
}
