# 14 B.7: Entra ID delante de `decide`, la función HTTP de la espera humana (Durable Functions),
# en lugar de la clave de función (secreto estático de la S.3, ASI03).
#
# Quien decide pide un token para esta aplicación: un operador (token delegado, scope
# `review.decide`) o, cuando el orquestador corra en Azure, su identidad gestionada (token de
# aplicación). La autenticación de App Service (Easy Auth) lo valida antes de que llegue a la
# función, y la función exige además el rol `Reviews.Decide` y toma de él quién decide, en lugar
# del `reviewer` del cuerpo.
#
# Con `app_role_assignment_required`, Entra solo emite el token a quien tenga el rol asignado: un
# usuario del tenant sin el rol no consigue ni el token.

locals {
  # Con el tenant, como los servidores MCP (política de App ID URI de Entra, ver main.tf).
  case_review_app_id_uri = "api://${local.tenant_id}/genaipocs-case-review"
  case_review_role       = "Reviews.Decide"
  case_review_scope      = "review.decide"
}

resource "azuread_application" "case_review" {
  display_name     = "genaipocs-case-review"
  identifier_uris  = [local.case_review_app_id_uri]
  sign_in_audience = "AzureADMyOrg"
  owners           = [data.azuread_client_config.current.object_id]

  api {
    # v1, como los servidores MCP: `aud` es el App ID URI e `iss`, https://sts.windows.net/<tenant>/.
    requested_access_token_version = local.token_version

    oauth2_permission_scope {
      id                         = uuidv5("url", "${local.case_review_app_id_uri}/${local.case_review_scope}")
      value                      = local.case_review_scope
      type                       = "Admin"
      enabled                    = true
      admin_consent_display_name = "Genaipocs: decidir revisiones de casos"
      admin_consent_description  = "La consola de operaciones devuelve la decisión humana a la espera de Durable Functions."
    }
  }

  app_role {
    id                   = uuidv5("url", "${local.case_review_app_id_uri}/role/${local.case_review_role}")
    value                = local.case_review_role
    allowed_member_types = ["User", "Application"]
    display_name         = "Decidir revisiones de casos"
    description          = "Aprobar o rechazar la acción congelada de un caso pendiente."
    enabled              = true
  }
}

resource "azuread_service_principal" "case_review" {
  client_id                    = azuread_application.case_review.client_id
  owners                       = [data.azuread_client_config.current.object_id]
  app_role_assignment_required = true
}

resource "azuread_app_role_assignment" "case_reviewer" {
  for_each            = toset(var.case_reviewer_object_ids)
  app_role_id         = azuread_service_principal.case_review.app_role_ids[local.case_review_role]
  principal_object_id = each.value
  resource_object_id  = azuread_service_principal.case_review.object_id
}

# Los mismos clientes de prueba que el gateway (la CLI de Azure): piden el token sin pantalla de
# consentimiento. En producción, la consola de operaciones de Genaipocs.
resource "azuread_application_pre_authorized" "case_review_test_client" {
  for_each             = toset(var.test_client_ids)
  application_id       = azuread_application.case_review.id
  authorized_client_id = each.value
  permission_ids       = values(azuread_application.case_review.oauth2_permission_scope_ids)
}
