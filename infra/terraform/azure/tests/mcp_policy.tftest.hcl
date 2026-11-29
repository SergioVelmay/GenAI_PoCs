# Pasada 6.P2: plan simulado de la política por tool en APIM (sin credenciales, sin red, sin coste).
# Comprueba que el fragmento generado desde contracts/policies.json entra en la política de cada
# servidor, después de validar el token y antes del rate limit.
#
#   terraform test   (en infra/terraform/azure; lo ejecuta la CI)

mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = {
      tenant_id       = "00000000-0000-0000-0000-000000000001"
      object_id       = "00000000-0000-0000-0000-000000000002"
      subscription_id = "00000000-0000-0000-0000-000000000003"
    }
  }

  mock_resource "azurerm_api_management" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.ApiManagement/service/apim-genaipocs-dev-swc-001"
    }
  }
}

mock_provider "azapi" {
  mock_resource "azapi_resource" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.ApiManagement/service/apim-genaipocs-dev-swc-001/apis/genaipocs-refunds"
    }
  }
}

variables {
  subscription_id     = "00000000-0000-0000-0000-000000000003"
  budget_email        = "alertas@genaipocs.example"
  apim_enabled        = true
  mcp_oidc_config_url = "https://login.microsoftonline.com/00000000-0000-0000-0000-000000000001/v2.0/.well-known/openid-configuration"
  mcp_server_base_urls = {
    catalog = "https://mcp.genaipocs.example/catalog"
    refunds = "https://mcp.genaipocs.example/refunds"
  }
}

run "each_server_gets_its_own_tool_policy" {
  command = plan

  assert {
    condition     = strcontains(azapi_resource.mcp_policy["refunds"].body.properties.value, "request_refund: reason no puede estar vacío")
    error_message = "La política de refunds lleva su regla de argumento."
  }

  assert {
    condition     = strcontains(azapi_resource.mcp_policy["catalog"].body.properties.value, "search_events: limit como máximo 5") && !strcontains(azapi_resource.mcp_policy["catalog"].body.properties.value, "request_refund")
    error_message = "Cada servidor solo lleva las reglas de sus tools."
  }

  assert {
    condition = alltrue([
      for p in azapi_resource.mcp_policy : length(split("</validate-jwt>", p.body.properties.value)[0]) < length(split("mcpPolicyDenied", p.body.properties.value)[0])
      && length(split("mcpPolicyDenied", p.body.properties.value)[0]) < length(split("rate-limit-by-key", p.body.properties.value)[0])
    ])
    error_message = "Orden: validar el token, aplicar la política y después el rate limit."
  }
}

# 6.P3: OAuth saliente con el credential manager (plan simulado; azapi valida el esquema).
run "partner_with_credential_manager" {
  command = plan

  variables {
    partner_enabled       = true
    partner_client_id     = "genaipocs"
    partner_client_secret = "solo-para-el-plan-simulado"
  }

  assert {
    condition     = azapi_resource.partner_provider[0].body.properties.identityProvider == "oauth2pkce" && azapi_resource.partner_provider[0].body.properties.oauth2.grantTypes.authorizationCode.scopes == "points:read"
    error_message = "Authorization code con PKCE y el scope de la API del partner."
  }

  assert {
    condition     = !strcontains(jsonencode(azapi_resource.partner_provider[0].body), "solo-para-el-plan-simulado")
    error_message = "El secreto va en sensitive_body, nunca en body (ni en el estado)."
  }

  assert {
    condition     = azapi_resource.partner_api[0].body.properties.format == "openapi+json" && jsondecode(azapi_resource.partner_api[0].body.properties.value).paths["/v1/me/points"].get.operationId == "get_partner_points"
    error_message = "La API se importa de la misma OpenAPI que AgentCore."
  }

  assert {
    condition     = strcontains(azapi_resource.partner_api_policy[0].body.properties.value, "get-authorization-context provider-id=\"partner\"")
    error_message = "La política busca la conexión del cliente en el credential manager."
  }
}
