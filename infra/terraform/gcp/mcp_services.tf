# Fase 15.4: los servidores MCP (catalog, ticketing, refunds) y el gateway propio en Cloud Run.
#
#   Azure                               AWS                              GCP
#   Container Apps + gateway propio     AgentCore Runtime / ECS          Cloud Run + gateway propio
#   OBO de Entra ID                     AgentCore Identity (RFC 8693)    signJwt de la cuenta del gateway
#   Ingress interno del entorno         IAM SigV4 / red privada          IAM de Cloud Run (run.invoker)
#
# Dos capas de autorización, con un token cada una:
#   1. Cloud Run (IAM): ID token de Google en `X-Serverless-Authorization`. A los servidores solo
#      los invoca la cuenta del gateway; al gateway, la de la aplicación. Sin él, 403 y el contenedor
#      ni arranca (un tercero no puede despertarlo ni gastar). El gateway también es privado: quien
#      lo llama manda este ID token además del token del cliente.
#   2. La aplicación (OAuth 2.1): `Authorization` llega intacto al contenedor. El gateway valida el
#      token de entrada y cada servidor, el JWT que el gateway firma para él (`aud` y scope suyos).
#
# Sesiones: con más de una instancia, un `Mcp-Session-Id` guardado en memoria se perdería al caer
# en otra. `FASTMCP_STATELESS_HTTP`: cada petición se basta sola y sobrevive al paso por cero. Hasta
# medirlo con dos, además, una sola instancia por servicio (`mcp_max_instances`).
#
# Datos: las tools llaman a `ticketing_api`, que necesita PostgreSQL (de pago por horas, sesión
# efímera de la 15.6+). Sin `ticketing_api_url` responden que el servicio no está disponible; lo demás
# (autenticación, metadatos RFC 9728, `tools/list`, política por tool, trazas) ya se puede probar.
#
# Coste: 0 € en reposo (los cuatro escalan a cero): es capa base. Una llamada por el gateway puede
# despertar cuatro instancias de 2 vCPU (servicio + collector) unos 15 min: ~7.200 vCPU-s de los
# 240.000 gratuitos al mes.

locals {
  mcp_services = var.mcp_services_enabled && var.mcp_image != "" ? 1 : 0
  mcp_ports    = { gateway = 8100, catalog = 8101, ticketing = 8102, refunds = 8103 }
  mcp_servers  = local.mcp_services == 1 ? toset(["catalog", "ticketing", "refunds"]) : toset([])
  mcp_names    = local.mcp_services == 1 ? toset(keys(local.mcp_ports)) : toset([])
  # URL determinista de Cloud Run: se conoce antes de crear el servicio (metadatos RFC 9728 y
  # direcciones que usa el gateway) y vale como audience del ID token.
  mcp_urls = {
    for s in local.mcp_names : s => "https://${local.name}-mcp-${s}-${data.google_project.current.number}.${var.region}.run.app"
  }

  # Los servidores validan el JWT que firma el gateway (6.G2).
  mcp_server_env = merge({
    MCP__ISSUER               = google_service_account.mcp_gateway.email
    MCP__JWKS_URI             = "https://www.googleapis.com/service_accounts/v1/metadata/jwk/${google_service_account.mcp_gateway.email}"
    MCP__AUTHORIZATION_SERVER = local.mcp_inbound.issuer
    }, var.ticketing_api_url == "" ? {} : {
    TICKETING_API__BASE_URL = var.ticketing_api_url
  })

  # Token de entrada del gateway. Con Identity Platform, el ID token del cliente y su claim
  # `customer_id`. Sin él (activarlo en un proyecto no se deshace), ID tokens de Google: valen para
  # probar el circuito, pero el `sub` no es un cliente de Genaipocs. Cualquier cuenta de Google puede
  # pedir uno con este audience: quien cierra el paso es `run.invoker`.
  mcp_inbound = var.identity_platform_enabled ? {
    issuer         = "https://securetoken.google.com/${var.project_id}"
    jwks_uri       = "https://www.googleapis.com/service_accounts/v1/metadata/jwk/securetoken@system.gserviceaccount.com"
    audience       = var.project_id
    customer_claim = "customer_id"
    } : {
    issuer         = "https://accounts.google.com"
    jwks_uri       = "https://www.googleapis.com/oauth2/v3/certs"
    audience       = "api://genaipocs-mcp/gateway"
    customer_claim = "sub"
  }

  mcp_gateway_env = {
    MCP__ISSUER                       = google_service_account.mcp_gateway.email
    MCP__EXCHANGER                    = "gcp"
    MCP__SIGNER_SERVICE_ACCOUNT       = google_service_account.mcp_gateway.email
    MCP__GATEWAY_AUTH__ISSUER         = local.mcp_inbound.issuer
    MCP__GATEWAY_AUTH__JWKS_URI       = local.mcp_inbound.jwks_uri
    MCP__GATEWAY_AUTH__AUDIENCE       = local.mcp_inbound.audience
    MCP__GATEWAY_AUTH__CUSTOMER_CLAIM = local.mcp_inbound.customer_claim
    # Ni Identity Platform ni los ID tokens de Google llevan scopes: los pone el gateway.
    MCP__GATEWAY_AUTH__REQUIRE_SCOPES = "false"
    MCP__SERVERS                      = jsonencode({ for s in local.mcp_servers : s => "${local.mcp_urls[s]}/mcp" })
  }
}

# Una identidad por servidor: mínimo privilegio y auditoría separada. No llaman a ninguna API de
# Google: solo escriben telemetría. La de la aplicación (Firestore, Gemini) les daría de más.
resource "google_service_account" "mcp_servers" {
  for_each = local.mcp_servers

  account_id   = "${local.name}-mcp-${each.key}"
  display_name = "Genaipocs ${var.environment}: servidor MCP ${each.key}"
  description  = "Identidad del servidor MCP ${each.key} en Cloud Run (15.4). Solo telemetría."

  depends_on = [google_project_service.enabled]
}

locals {
  mcp_telemetry_members = var.observability_enabled ? {
    for s in local.mcp_names : s => s == "gateway" ? google_service_account.mcp_gateway.member : google_service_account.mcp_servers[s].member
  } : {}
}

resource "google_project_iam_member" "mcp_telemetry_writer" {
  for_each = local.mcp_telemetry_members

  project = var.project_id
  role    = "roles/telemetry.writer"
  member  = each.value
}

resource "google_project_iam_member" "mcp_metric_writer" {
  for_each = local.mcp_telemetry_members

  project = var.project_id
  role    = "roles/monitoring.metricWriter"
  member  = each.value
}

resource "google_cloud_run_v2_service" "mcp" {
  for_each = local.mcp_names

  name     = "${local.name}-mcp-${each.key}"
  location = var.region
  labels   = merge(local.labels, { service = "mcp-${each.key}" })

  ingress              = "INGRESS_TRAFFIC_ALL"
  invoker_iam_disabled = false
  deletion_protection  = false

  template {
    service_account                  = each.key == "gateway" ? google_service_account.mcp_gateway.email : google_service_account.mcp_servers[each.key].email
    max_instance_request_concurrency = 40
    timeout                          = "60s"

    scaling {
      min_instance_count = 0
      max_instance_count = var.mcp_max_instances
    }

    containers {
      name  = "mcp"
      image = var.mcp_image
      # El ENTRYPOINT es `python -m genaipocs_mcp`; el argumento elige el servidor y su puerto.
      args       = [each.key]
      depends_on = var.observability_enabled ? ["collector"] : []

      ports {
        container_port = local.mcp_ports[each.key]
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
        for_each = merge(
          local.service_telemetry_env,
          each.key == "gateway" ? local.mcp_gateway_env : local.mcp_server_env,
          {
            TELEMETRY__SERVICE_NAME = "genaipocs-mcp-${each.key}"
            ENVIRONMENT             = var.environment
            # Los cuatro: sin él, los logs en formato gcp no arrancan (ruta de la traza).
            GCP__PROJECT             = var.project_id
            GCP__REGION              = var.region
            MCP__AUTH                = "jwt"
            MCP__PUBLIC_URL_TEMPLATE = local.mcp_urls[each.key]
            FASTMCP_STATELESS_HTTP   = "true"
          }
        )
        content {
          name  = env.key
          value = env.value
        }
      }

      startup_probe {
        http_get {
          path = "/health"
          port = local.mcp_ports[each.key]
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

  depends_on = [
    google_service_account_iam_member.mcp_gateway_self_sign,
    google_project_iam_member.mcp_telemetry_writer,
    google_project_iam_member.mcp_metric_writer,
  ]
}

# A cada servidor solo lo invoca el gateway: ni la aplicación ni otro servidor pueden saltárselo.
resource "google_cloud_run_v2_service_iam_member" "mcp_server_invoker" {
  for_each = local.mcp_servers

  name     = google_cloud_run_v2_service.mcp[each.key].name
  location = var.region
  role     = "roles/run.invoker"
  member   = google_service_account.mcp_gateway.member
}

# Los agentes (cuenta de la aplicación) solo ven el gateway.
resource "google_cloud_run_v2_service_iam_member" "mcp_gateway_invoker" {
  count = local.mcp_services

  name     = google_cloud_run_v2_service.mcp["gateway"].name
  location = var.region
  role     = "roles/run.invoker"
  member   = google_service_account.app.member
}

# Un servidor caído no tumba el gateway: sirve las tools de los demás y `tools/list` responde 200 sin
# las que faltan. El gateway escribe esta línea (`genaipocs_mcp/availability.py`, PR #77) y aquí se
# cuenta por servidor y tipo de error.
resource "google_logging_metric" "mcp_server_unavailable" {
  count = var.observability_enabled ? local.mcp_services : 0

  name        = "${local.name}-mcp-server-unavailable"
  description = "Veces que el gateway MCP no ha podido hablar con un servidor."
  filter = join(" AND ", [
    "resource.type=\"cloud_run_revision\"",
    "resource.labels.service_name=\"${local.name}-mcp-gateway\"",
    "jsonPayload.message:\"mcp_server_unavailable server=\"",
  ])

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"

    labels {
      key         = "server"
      description = "Servidor MCP que no responde."
    }
    labels {
      key         = "error"
      description = "Tipo de la excepción que lo causó."
    }
  }

  label_extractors = {
    server = "REGEXP_EXTRACT(jsonPayload.message, \"server=([a-z_]+)\")"
    error  = "REGEXP_EXTRACT(jsonPayload.message, \"error=([A-Za-z_]+)\")"
  }

  depends_on = [google_project_service.enabled]
}

resource "google_monitoring_alert_policy" "mcp_server_unavailable" {
  count = var.observability_enabled ? local.mcp_services : 0

  display_name          = "${local.name} · servidor MCP caído"
  combiner              = "OR"
  severity              = "WARNING"
  notification_channels = [google_monitoring_notification_channel.oncall[0].id]
  user_labels           = local.labels

  conditions {
    display_name = "El gateway no puede hablar con un servidor"

    condition_threshold {
      filter     = "resource.type=\"cloud_run_revision\" AND metric.type=\"logging.googleapis.com/user/${google_logging_metric.mcp_server_unavailable[0].name}\""
      comparison = "COMPARISON_GT"
      # Una llamada escribe hasta dos líneas, y un token que el emisor rechaza también cuenta: más
      # de 4 en 10 minutos son al menos tres llamadas, no un usuario suelto.
      threshold_value = 4
      duration        = "0s"

      aggregations {
        alignment_period     = "600s"
        per_series_aligner   = "ALIGN_SUM"
        cross_series_reducer = "REDUCE_SUM"
        group_by_fields      = ["metric.label.server", "metric.label.error"]
      }
    }
  }

  alert_strategy {
    auto_close = "86400s"
  }

  documentation {
    subject   = "Un servidor MCP no responde al gateway"
    content   = "Los agentes siguen, pero sin las tools de ese servidor. Las etiquetas dicen cuál (`server`) y el tipo de error (`error`). Si es de red, mirar el arranque y los logs de `${local.name}-mcp-<server>`; si es de permisos, su `roles/run.invoker` (tarda hasta unos 45 s en propagarse tras un `apply`); si es del intercambio de tokens, la cuenta que firma."
    mime_type = "text/markdown"
  }
}
