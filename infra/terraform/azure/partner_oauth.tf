# Pasada 6.P3, carril A en Azure: OAuth saliente (3LO) con el credential manager de APIM.
# Un authorization provider (OAuth 2.0 con PKCE) para el partner y la API REST del partner en
# APIM: la política `get-authorization-context` busca la conexión del propio cliente
# (user-delegated, `authorization-id` = su `oid`) e inyecta su token. La conexión se crea la
# primera vez con el enlace de login que da APIM (consentimiento): el equivalente de la
# elicitación por URL del gateway propio.
# Desactivado por defecto (partner_enabled = false); exige apim_enabled (Developer ~50 $/mes).
# Límite: el mapeo de una API REST a tools MCP ("exponer como servidor MCP") no está en la API
# pública de ARM (2025-09-01-preview); se hace en el portal (pendientes-cloud.md).
# Equivale a: genaipocs_mcp.third_party (carril B), AgentCore Identity (AWS) y Agent Identity (GCP).

locals {
  partner_apim = var.apim_enabled && var.partner_enabled ? 1 : 0
  partner_openapi = jsonencode(merge(
    jsondecode(file("${path.module}/../../../services/mcp_servers/contracts/partner_openapi.json")),
    { servers = [{ url = var.partner_api_url }] },
  ))
  # El token del cliente (Entra ID) identifica la conexión; su `oid` es la clave por usuario.
  partner_policy = <<-XML
    <policies>
      <inbound>
        <base />
        <validate-jwt header-name="Authorization" require-scheme="Bearer" failed-validation-httpcode="401" output-token-variable-name="customerJwt">
          <openid-config url="${var.mcp_oidc_config_url}" />
          <audiences>
            <audience>${replace(var.mcp_audience_template, "{server}", "gateway")}</audience>
          </audiences>
        </validate-jwt>
        <get-authorization-context provider-id="partner"
          authorization-id="@(((Jwt)context.Variables[&quot;customerJwt&quot;]).Claims.GetValueOrDefault(&quot;oid&quot;, &quot;&quot;))"
          context-variable-name="partnerAuth" identity-type="jwt"
          identity="@(context.Request.Headers.GetValueOrDefault(&quot;Authorization&quot;, &quot;&quot;).Replace(&quot;Bearer &quot;, &quot;&quot;))"
          ignore-error="false" />
        <set-header name="Authorization" exists-action="override">
          <value>@(&quot;Bearer &quot; + ((Authorization)context.Variables.GetValueOrDefault(&quot;partnerAuth&quot;))?.AccessToken)</value>
        </set-header>
      </inbound>
      <backend>
        <forward-request />
      </backend>
      <outbound>
        <base />
      </outbound>
      <on-error>
        <base />
      </on-error>
    </policies>
  XML
}

resource "azapi_resource" "partner_provider" {
  count     = local.partner_apim
  type      = "Microsoft.ApiManagement/service/authorizationProviders@2025-09-01-preview"
  name      = "partner"
  parent_id = azurerm_api_management.mcp[0].id

  body = {
    properties = {
      displayName      = "Programa de puntos del partner"
      identityProvider = "oauth2pkce"
      oauth2 = {
        grantTypes = {
          authorizationCode = {
            clientId         = var.partner_client_id
            authorizationUrl = var.partner_authorize_url
            tokenUrl         = var.partner_token_url
            refreshUrl       = var.partner_token_url
            scopes           = "points:read"
          }
        }
      }
    }
  }

  # El secreto no queda en el estado (write-only); se rota subiendo la versión.
  sensitive_body = {
    properties = {
      oauth2 = {
        grantTypes = {
          authorizationCode = {
            clientSecret = var.partner_client_secret
          }
        }
      }
    }
  }
  sensitive_body_version = {
    "properties.oauth2.grantTypes.authorizationCode.clientSecret" = tostring(var.partner_credentials_version)
  }
}

resource "azapi_resource" "partner_api" {
  count     = local.partner_apim
  type      = "Microsoft.ApiManagement/service/apis@2025-09-01-preview"
  name      = "genaipocs-partner"
  parent_id = azurerm_api_management.mcp[0].id

  body = {
    properties = {
      displayName          = "Partner: puntos del cliente"
      path                 = "genaipocs-partner"
      protocols            = ["https"]
      serviceUrl           = var.partner_api_url
      subscriptionRequired = false
      # Las operaciones salen de la misma OpenAPI que el target de AgentCore.
      format = "openapi+json"
      value  = local.partner_openapi
    }
  }
}

resource "azapi_resource" "partner_api_policy" {
  count     = local.partner_apim
  type      = "Microsoft.ApiManagement/service/apis/policies@2025-09-01-preview"
  name      = "policy"
  parent_id = azapi_resource.partner_api[0].id

  body = {
    properties = {
      format = "rawxml"
      value  = local.partner_policy
    }
  }

  depends_on = [azapi_resource.partner_provider]
}
