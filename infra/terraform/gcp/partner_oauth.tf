# Pasada 6.P3, carril A en GCP: OAuth saliente (3LO) con Agent Identity.
# Un auth provider de tres patas (authorization code con PKCE) para el partner, la API del partner
# registrada en Agent Registry como endpoint y el binding agente → endpoint con ese auth provider:
# Agent Gateway inyecta el token del cliente en la salida del agente y, si no hay consentimiento,
# Agent Identity devuelve la URL para obtenerlo (consentimiento guardado, no OBO).
# Desactivado por defecto (partner_enabled = false); exige agent_gateway_enabled (preview).
# El binding necesita las URN del agente y del endpoint en el registro, que solo existen tras
# desplegar: van por variable (pendientes-cloud.md).
# Equivale a: genaipocs_mcp.third_party (carril B), AgentCore Identity (AWS) y credential manager
# de APIM (Azure).

locals {
  partner = var.partner_enabled && var.agent_gateway_enabled ? 1 : 0
  partner_binding = (
    local.partner == 1 && var.partner_agent_urn != "" && var.partner_endpoint_urn != "" ? 1 : 0
  )
}

resource "google_agent_identity_auth_provider" "partner" {
  count            = local.partner
  location         = var.agent_gateway_region
  auth_provider_id = "genaipocs-partner"
  description      = "Programa de puntos del partner: token del cliente con su consentimiento."
  allowed_scopes   = ["points:read"]
  # Solo el agente de reservas puede pedir tokens de este proveedor.
  workload_ids = local.agent_platform_runtime == 1 ? [local.agent_principal] : []

  auth_provider_type_params {
    three_legged_oauth {
      authorization_url        = var.partner_authorize_url
      token_url                = var.partner_token_url
      client_id                = var.partner_client_id
      client_secret_wo         = var.partner_client_secret
      client_secret_wo_version = var.partner_credentials_version
      enable_pkce              = true
      default_continue_uri     = var.partner_return_url
    }
  }

  depends_on = [google_project_service.enabled]
}

# La API del partner no es un servidor MCP: se registra como endpoint HTTP sin especificación.
resource "google_agent_registry_service" "partner" {
  count        = local.partner
  location     = var.agent_gateway_region
  service_id   = "genaipocs-partner"
  display_name = "Partner: puntos del cliente"
  description  = "API de puntos del partner (OAuth 3LO, pasada 6.P3)."

  interfaces {
    protocol_binding = "HTTP_JSON"
    url              = var.partner_api_url
  }

  endpoint_spec {
    type = "NO_SPEC"
  }

  depends_on = [google_project_service.enabled]
}

resource "google_agent_registry_binding" "partner" {
  count        = local.partner_binding
  location     = var.agent_gateway_region
  binding_id   = "booking-partner"
  display_name = "Agente de reservas → partner"

  source {
    identifier = var.partner_agent_urn
  }

  target {
    identifier = var.partner_endpoint_urn
  }

  auth_provider_binding {
    auth_provider = google_agent_identity_auth_provider.partner[0].name
    scopes        = ["points:read"]
    continue_uri  = var.partner_return_url
  }
}
