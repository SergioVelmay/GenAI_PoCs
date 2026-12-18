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
