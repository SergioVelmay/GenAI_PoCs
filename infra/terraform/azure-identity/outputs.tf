output "tenant_id" {
  description = "Tenant de Entra (MCP__ENTRA__TENANT_ID)."
  value       = data.azuread_client_config.current.tenant_id
}

output "gateway_client_id" {
  description = "Client ID del gateway (MCP__ENTRA__CLIENT_ID)."
  value       = azuread_application.gateway.client_id
}

output "gateway_client_secret" {
  description = "Secreto de la prueba (MCP__ENTRA__CLIENT_SECRET); solo con gateway_secret_enabled."
  value       = one(azuread_application_password.gateway[*].value)
  sensitive   = true
}

output "issuer" {
  description = "Emisor de los tokens v1 (MCP__ISSUER y MCP__GATEWAY_AUTH__ISSUER)."
  value       = "https://sts.windows.net/${data.azuread_client_config.current.tenant_id}/"
}

output "jwks_uri" {
  description = "Claves de firma de Entra (MCP__JWKS_URI)."
  value       = "https://login.microsoftonline.com/${data.azuread_client_config.current.tenant_id}/discovery/v2.0/keys"
}

output "case_review_client_id" {
  description = "Client ID de la aplicación de la espera humana (case_review_entra_client_id del módulo azure)."
  value       = azuread_application.case_review.client_id
}

output "case_review_app_id_uri" {
  description = "Audiencia del token de `decide` (ORCHESTRATOR__REVIEW_AZURE_TOKEN_SCOPE = <uri>/.default)."
  value       = local.case_review_app_id_uri
}

output "mcp_audience_template" {
  description = "MCP__AUDIENCE_TEMPLATE: App ID URI de cada servidor, con el tenant (14 B.7)."
  value       = "${local.mcp_uri_prefix}/{server}"
}

output "gateway_app_id_uri" {
  description = "MCP__GATEWAY_AUTH__AUDIENCE: audiencia del token de entrada del gateway."
  value       = local.gateway_app_id_uri
}

output "a2a_audience_template" {
  description = "A2A__AUDIENCE_TEMPLATE: App ID URI de cada especialista, con el tenant."
  value       = "${local.a2a_uri_prefix}/{specialist}"
}
