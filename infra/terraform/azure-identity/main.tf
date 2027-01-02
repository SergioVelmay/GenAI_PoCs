# Identidad del MCP Gateway en Entra ID para el OBO real (S.6, parte 5; se aplica en la 14 B).
#
# Módulo aparte del de `azure` a propósito:
# - Los registros de aplicación son objetos del **tenant**, no de la suscripción: no los cubren
#   los créditos, las etiquetas ni el barrido de costes.
# - No cuestan nada y sobreviven a las sesiones: la 14 B destruye la infraestructura al terminar
#   cada sesión, pero no hace falta volver a registrar las aplicaciones (ni a dar el
#   consentimiento) cada vez.
# - Piden otro permiso (crear aplicaciones y dar consentimiento de administrador), no el de
#   colaborador de la suscripción.
#
# Flujo: el cliente pide un token para el gateway (aud = App ID URI del gateway). El gateway,
# cliente confidencial, lo canjea por OBO por un token de cada servidor (aud = su App ID URI y
# solo su scope). El servidor saca el cliente de `oid` con el mapeo `MCP__IDENTITY_LINKS`.

locals {
  # Mismos scopes que `genaipocs_mcp.auth.SERVER_SCOPES`.
  server_scopes = {
    catalog   = "catalog:read"
    ticketing = "orders:read"
    refunds   = "refunds:write"
  }
  # Tokens v1: `aud` es el App ID URI (lo que espera `MCP__AUDIENCE_TEMPLATE`) e `iss` es
  # https://sts.windows.net/<tenant>/. En v2, `aud` sería el client_id de cada aplicación.
  token_version = 1
  # 14 B.7: la política por defecto de Entra exige que un App ID URI nuevo lleve el ID del tenant,
  # un dominio verificado o el app ID (400 InvalidUniqueTenantIdentifierAsPerAppPolicy con
  # api://genaipocs-mcp/<servidor>). Con el tenant: api://<tenant>/genaipocs-mcp/<servidor>, y
  # MCP__AUDIENCE_TEMPLATE sale del output mcp_audience_template.
  tenant_id          = data.azuread_client_config.current.tenant_id
  mcp_uri_prefix     = "api://${local.tenant_id}/genaipocs-mcp"
  gateway_app_id_uri = var.gateway_app_id_uri != "" ? var.gateway_app_id_uri : "api://${local.tenant_id}/genaipocs-mcp-gateway"
}

data "azuread_client_config" "current" {}

resource "azuread_application" "server" {
  for_each         = local.server_scopes
  display_name     = "genaipocs-mcp-${each.key}"
  identifier_uris  = ["${local.mcp_uri_prefix}/${each.key}"]
  sign_in_audience = "AzureADMyOrg"
  owners           = [data.azuread_client_config.current.object_id]

  api {
    requested_access_token_version = local.token_version

    oauth2_permission_scope {
      id                         = uuidv5("url", "${local.mcp_uri_prefix}/${each.key}/${each.value}")
      value                      = each.value
      type                       = "Admin"
      enabled                    = true
      admin_consent_display_name = "Genaipocs MCP ${each.key}: ${each.value}"
      admin_consent_description  = "El MCP Gateway llama a ${each.key} en nombre del cliente."
    }
  }
}

resource "azuread_service_principal" "server" {
  for_each  = azuread_application.server
  client_id = each.value.client_id
  owners    = [data.azuread_client_config.current.object_id]
}

# El gateway expone los tres scopes (el cliente pide la unión, como `GATEWAY_SCOPES`) y los pide
# a cada servidor como permiso delegado.
resource "azuread_application" "gateway" {
  display_name     = "genaipocs-mcp-gateway"
  identifier_uris  = [local.gateway_app_id_uri]
  sign_in_audience = "AzureADMyOrg"
  owners           = [data.azuread_client_config.current.object_id]

  api {
    requested_access_token_version = local.token_version

    dynamic "oauth2_permission_scope" {
      for_each = local.server_scopes
      content {
        id                         = uuidv5("url", "${local.gateway_app_id_uri}/${oauth2_permission_scope.value}")
        value                      = oauth2_permission_scope.value
        type                       = "User"
        enabled                    = true
        admin_consent_display_name = "Genaipocs MCP Gateway: ${oauth2_permission_scope.value}"
        admin_consent_description  = "El agente usa las tools de ${oauth2_permission_scope.key} en nombre del cliente."
        user_consent_display_name  = "Usar las tools de ${oauth2_permission_scope.key} de Genaipocs"
        user_consent_description   = "El asistente de Genaipocs consulta ${oauth2_permission_scope.key} en tu nombre."
      }
    }
  }

  dynamic "required_resource_access" {
    for_each = azuread_application.server
    content {
      resource_app_id = required_resource_access.value.client_id
      resource_access {
        id   = required_resource_access.value.oauth2_permission_scope_ids[local.server_scopes[required_resource_access.key]]
        type = "Scope"
      }
    }
  }
}

resource "azuread_service_principal" "gateway" {
  client_id = azuread_application.gateway.client_id
  owners    = [data.azuread_client_config.current.object_id]
}

# Consentimiento de administrador del OBO: el gateway puede pedir el scope de cada servidor en
# nombre de cualquier usuario del tenant (sin `user_object_id` = para todos).
resource "azuread_service_principal_delegated_permission_grant" "gateway_to_server" {
  for_each                             = local.server_scopes
  service_principal_object_id          = azuread_service_principal.gateway.object_id
  resource_service_principal_object_id = azuread_service_principal.server[each.key].object_id
  claim_values                         = [each.value]
}

# Secreto del gateway, corto: solo para la prueba de extremo a extremo desde local. En Container
# Apps, la credencial federada de abajo, sin secreto.
resource "azuread_application_password" "gateway" {
  count          = var.gateway_secret_enabled ? 1 : 0
  application_id = azuread_application.gateway.id
  display_name   = "obo-e2e-local"
  end_date       = timeadd(plantimestamp(), "${var.gateway_secret_hours}h")

  lifecycle {
    ignore_changes = [end_date]
  }
}

# 14 B.8b: credencial federada del gateway en Container Apps. Entra acepta como aserción de cliente
# un token de su propio emisor cuyo `sub` es el object ID de la identidad gestionada **asignada por
# el usuario** (la del sistema no se admite). Sin secreto que rotar ni que filtrar.
resource "azuread_application_federated_identity_credential" "gateway" {
  count          = var.gateway_federated_principal_id != "" ? 1 : 0
  application_id = azuread_application.gateway.id
  display_name   = "container-apps-mcp-gateway"
  description    = "Gateway MCP en Container Apps: identidad gestionada del módulo azure."
  issuer         = "https://login.microsoftonline.com/${local.tenant_id}/v2.0"
  subject        = var.gateway_federated_principal_id
  audiences      = ["api://AzureADTokenExchange"]
}

# Clientes que pueden pedir el token del gateway sin pantalla de consentimiento (la prueba usa
# la CLI de Azure). En producción, la app de Genaipocs.
resource "azuread_application_pre_authorized" "test_client" {
  for_each             = toset(var.test_client_ids)
  application_id       = azuread_application.gateway.id
  authorized_client_id = each.value
  permission_ids       = values(azuread_application.gateway.oauth2_permission_scope_ids)
}
