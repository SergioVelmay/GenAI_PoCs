# Plan simulado (sin credenciales, sin red, sin coste) de la identidad de los especialistas A2A.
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

run "one_application_per_specialist_with_an_application_only_role" {
  command = plan

  assert {
    condition     = toset(flatten([for a in azuread_application.specialist : a.identifier_uris])) == toset([for s in ["refunds", "creative", "knowledge"] : replace(output.a2a_audience_template, "{specialist}", s)]) && output.a2a_audience_template == "api://00000000-0000-0000-0000-000000000001/genaipocs-agents/{specialist}"
    error_message = "Una audiencia por especialista, la que espera A2A__AUDIENCE_TEMPLATE."
  }

  assert {
    condition     = alltrue([for a in azuread_application.specialist : [for r in a.app_role : r.value] == ["cases:handle"] && alltrue([for r in a.app_role : r.allowed_member_types == toset(["Application"])]) && length(a.api[0].oauth2_permission_scope) == 0])
    error_message = "Un único rol, solo para aplicaciones, y sin scopes delegados."
  }

  assert {
    condition     = alltrue([for a in azuread_application.specialist : a.api[0].requested_access_token_version == 1]) && alltrue([for sp in azuread_service_principal.specialist : sp.app_role_assignment_required])
    error_message = "Tokens v1 (aud = App ID URI), y sin el rol Entra no emite el token."
  }

  assert {
    condition     = length(azuread_app_role_assignment.orchestrator) == 0
    error_message = "Nadie tiene el rol hasta que se da la identidad del orquestador."
  }
}

run "only_the_orchestrator_gets_the_role" {
  command = plan

  variables {
    a2a_orchestrator_principal_id = "00000000-0000-0000-0000-0000000000bb"
  }

  assert {
    condition     = toset(keys(azuread_app_role_assignment.orchestrator)) == toset(["refunds", "creative", "knowledge"]) && alltrue([for a in azuread_app_role_assignment.orchestrator : a.principal_object_id == "00000000-0000-0000-0000-0000000000bb"])
    error_message = "El rol de los tres especialistas, solo para esa identidad."
  }
}

run "the_orchestrator_is_an_object_id" {
  command = plan

  variables {
    a2a_orchestrator_principal_id = "id-orch-genaipocs-dev-swc-002"
  }

  expect_failures = [var.a2a_orchestrator_principal_id]
}
