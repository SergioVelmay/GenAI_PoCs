# Especialistas A2A en Entra ID (9.5, desplegados en la 14 B): una aplicación por especialista, con
# el app role `cases:handle` para el orquestador.
#
# El orquestador pide el token con su identidad gestionada: es un permiso de aplicación, no de
# usuario. El especialista exige la audiencia, el rol y el object ID de quien llama (`CallerPolicy`).
#
# - `app_role_assignment_required`: sin el rol asignado, Entra no emite ni el token.
# - Aplicar antes de que el orquestador pida su primer token: Azure guarda en caché los de las
#   identidades gestionadas, y uno sin `roles` seguiría dando 403 con el rol ya asignado.

locals {
  a2a_specialists = toset(["refunds", "creative", "knowledge"])
  a2a_uri_prefix  = "api://${local.tenant_id}/genaipocs-agents"
  a2a_role        = "cases:handle" # A2A__SCOPE
}

resource "azuread_application" "specialist" {
  for_each         = local.a2a_specialists
  display_name     = "genaipocs-agent-${each.key}"
  identifier_uris  = ["${local.a2a_uri_prefix}/${each.key}"]
  sign_in_audience = "AzureADMyOrg"
  owners           = [data.azuread_client_config.current.object_id]

  api {
    requested_access_token_version = local.token_version
  }

  app_role {
    id                   = uuidv5("url", "${local.a2a_uri_prefix}/${each.key}/role/${local.a2a_role}")
    value                = local.a2a_role
    allowed_member_types = ["Application"] # Ningún usuario puede tenerlo.
    display_name         = "Traspasar casos a ${each.key}"
    description          = "El orquestador de Genaipocs entrega casos al especialista ${each.key}."
    enabled              = true
  }
}

resource "azuread_service_principal" "specialist" {
  for_each                     = azuread_application.specialist
  client_id                    = each.value.client_id
  owners                       = [data.azuread_client_config.current.object_id]
  app_role_assignment_required = true
}

resource "azuread_app_role_assignment" "orchestrator" {
  for_each            = var.a2a_orchestrator_principal_id != "" ? local.a2a_specialists : toset([])
  app_role_id         = azuread_service_principal.specialist[each.key].app_role_ids[local.a2a_role]
  principal_object_id = var.a2a_orchestrator_principal_id
  resource_object_id  = azuread_service_principal.specialist[each.key].object_id
}
