# S.6, parte 5: plan simulado (sin credenciales, sin red, sin coste) de la identidad del OBO.
#
#   terraform test   (en infra/terraform/azure-identity; lo ejecuta la CI)

mock_provider "azuread" {
  mock_data "azuread_client_config" {
    defaults = {
      tenant_id = "00000000-0000-0000-0000-000000000001"
      object_id = "00000000-0000-0000-0000-000000000002"
    }
  }
}

run "servers_get_their_own_audience_and_one_scope" {
  command = plan

  assert {
    condition     = toset(flatten([for a in azuread_application.server : a.identifier_uris])) == toset(["api://00000000-0000-0000-0000-000000000001/genaipocs-mcp/catalog", "api://00000000-0000-0000-0000-000000000001/genaipocs-mcp/ticketing", "api://00000000-0000-0000-0000-000000000001/genaipocs-mcp/refunds"])
    error_message = "Cada servidor tiene que tener el App ID URI que espera MCP__AUDIENCE_TEMPLATE."
  }

  assert {
    condition     = alltrue([for a in azuread_application.server : length(a.api[0].oauth2_permission_scope) == 1])
    error_message = "Cada servidor expone un único scope (sin token passthrough entre servidores)."
  }

  assert {
    condition     = alltrue([for a in azuread_application.server : a.api[0].requested_access_token_version == 1])
    error_message = "Tokens v1: el aud es el App ID URI; con v2 sería el client_id."
  }
}

run "obo_grant_covers_exactly_the_server_scopes" {
  command = plan

  assert {
    condition     = { for k, g in azuread_service_principal_delegated_permission_grant.gateway_to_server : k => g.claim_values } == { catalog = toset(["catalog:read"]), ticketing = toset(["orders:read"]), refunds = toset(["refunds:write"]) }
    error_message = "El consentimiento del gateway tiene que dar a cada servidor solo su scope."
  }
}

run "no_secret_or_test_client_by_default" {
  command = plan

  assert {
    condition     = length(azuread_application_password.gateway) == 0 && length(azuread_application_pre_authorized.test_client) == 0 && length(azuread_application_federated_identity_credential.gateway) == 0
    error_message = "El secreto y los clientes de prueba solo existen cuando se pide la prueba E2E."
  }
}

run "gateway_trusts_only_its_managed_identity" {
  command = plan

  variables {
    gateway_federated_principal_id = "00000000-0000-0000-0000-0000000000cc"
  }

  assert {
    condition = (
      azuread_application_federated_identity_credential.gateway[0].subject == "00000000-0000-0000-0000-0000000000cc"
      && azuread_application_federated_identity_credential.gateway[0].issuer == "https://login.microsoftonline.com/00000000-0000-0000-0000-000000000001/v2.0"
      && azuread_application_federated_identity_credential.gateway[0].audiences == tolist(["api://AzureADTokenExchange"])
      && length(azuread_application_password.gateway) == 0
    )
    error_message = "Credencial federada: solo esa identidad, del emisor del tenant y con la audiencia de intercambio; sin secreto."
  }
}

run "federated_principal_is_an_object_id" {
  command = plan

  variables {
    gateway_federated_principal_id = "id-mcpgw-genaipocs-dev-swc-002"
  }

  expect_failures = [var.gateway_federated_principal_id]
}

run "short_lived_secret_for_the_e2e_test" {
  command = plan

  variables {
    gateway_secret_enabled = true
    gateway_secret_hours   = 8
  }

  assert {
    condition     = length(azuread_application_password.gateway) == 1
    error_message = "Con gateway_secret_enabled hay un secreto (y solo uno)."
  }
}

run "secret_cannot_live_more_than_a_week" {
  command = plan

  variables {
    gateway_secret_enabled = true
    gateway_secret_hours   = 720
  }

  expect_failures = [var.gateway_secret_hours]
}

run "case_review_needs_the_role_to_get_a_token" {
  command = plan

  variables {
    case_reviewer_object_ids = ["00000000-0000-0000-0000-000000000003"]
    test_client_ids          = ["04b07795-8ddb-461a-bbee-02f9e1bf7b46"]
  }

  assert {
    condition = (
      azuread_service_principal.case_review.app_role_assignment_required
      && azuread_application.case_review.identifier_uris == toset(["api://00000000-0000-0000-0000-000000000001/genaipocs-case-review"])
      && azuread_application.case_review.api[0].requested_access_token_version == 1
    )
    error_message = "Sin el rol asignado, Entra no emite el token de la espera humana."
  }

  assert {
    condition     = [for r in azuread_application.case_review.app_role : r.value] == ["Reviews.Decide"] && length(azuread_app_role_assignment.case_reviewer) == 1
    error_message = "Un único rol, Reviews.Decide, asignado a quien decide."
  }
}
