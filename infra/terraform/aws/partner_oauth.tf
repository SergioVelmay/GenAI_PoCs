# Pasada 6.P3, carril A en AWS: OAuth saliente (3LO) con AgentCore Identity.
# La API del partner entra en el MCP Gateway como target OpenAPI; AgentCore Identity guarda en su
# token vault el token de cada cliente (authorization code) y lo inyecta en cada llamada. La
# primera vez, el gateway devuelve al agente la URL de consentimiento (elicitación) y, tras
# autorizar, el partner vuelve a `partner_return_url`.
# Desactivado por defecto (partner_enabled = false); exige mcp_gateway_enabled. Coste: ~0 en
# reposo (Identity y Gateway se pagan por uso).
# Equivale a: genaipocs_mcp.third_party (carril B), credential manager de APIM (Azure) y auth
# provider 3LO de Agent Identity (GCP).

locals {
  partner = var.mcp_gateway_enabled && var.partner_enabled ? 1 : 0
  # Misma descripción de la API que usa APIM; el servidor real sustituye al simulador local.
  partner_openapi = jsonencode(merge(
    jsondecode(file("${path.module}/../../../services/mcp_servers/contracts/partner_openapi.json")),
    { servers = [{ url = var.partner_api_url }] },
  ))
}

# Cliente de Genaipocs en el IdP del partner. Sin discovery: el partner publica sus endpoints.
resource "aws_bedrockagentcore_oauth2_credential_provider" "partner" {
  count                      = local.partner
  name                       = "${local.name}-partner"
  credential_provider_vendor = "CustomOauth2"

  oauth2_provider_config {
    custom_oauth2_provider_config {
      client_id_wo                  = var.partner_client_id
      client_secret_wo              = var.partner_client_secret
      client_credentials_wo_version = var.partner_credentials_version

      oauth_discovery {
        authorization_server_metadata {
          issuer                 = var.partner_issuer
          authorization_endpoint = var.partner_authorize_url
          token_endpoint         = var.partner_token_url
          response_types         = ["code"]
        }
      }
    }
  }
}

resource "aws_bedrockagentcore_gateway_target" "partner" {
  count              = local.partner
  name               = "partner"
  gateway_identifier = aws_bedrockagentcore_gateway.mcp[0].gateway_id
  description        = "API de puntos del partner en nombre del cliente (OAuth 3LO)"

  credential_provider_configuration {
    oauth {
      provider_arn = aws_bedrockagentcore_oauth2_credential_provider.partner[0].credential_provider_arn
      scopes       = ["points:read"]
      # 3LO: el token es del cliente (consentimiento), no de Genaipocs (2LO, CLIENT_CREDENTIALS).
      grant_type         = "AUTHORIZATION_CODE"
      default_return_url = var.partner_return_url
    }
  }

  target_configuration {
    mcp {
      open_api_schema {
        inline_payload {
          payload = local.partner_openapi
        }
      }
    }
  }
}
