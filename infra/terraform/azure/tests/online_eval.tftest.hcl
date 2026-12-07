# Pasada 12.P5: plan simulado (sin credenciales, sin red, sin coste) del permiso de la evaluación
# continua de Foundry. La regla la crea scripts/provision_foundry_online_eval.py (sin ARM).
# Los ids se conocen tras el apply: `override_during = plan` los fija en el plan.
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

  mock_resource "azurerm_cognitive_account" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-test/providers/Microsoft.CognitiveServices/accounts/aif-test"
    }
  }

  mock_resource "azurerm_cognitive_account_project" {
    override_during = plan
    defaults = {
      id       = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-test/providers/Microsoft.CognitiveServices/accounts/aif-test/projects/genaipocs"
      identity = { principal_id = "00000000-0000-0000-0000-0000000000aa", tenant_id = "00000000-0000-0000-0000-000000000001" }
    }
  }
}

mock_provider "azapi" {}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000003"
  budget_email    = "alertas@genaipocs.example"
  foundry_enabled = true
}

run "online_eval_disabled_by_default" {
  command = plan

  assert {
    condition     = length(azurerm_role_assignment.foundry_project_online_eval) == 0
    error_message = "Sin online_eval_enabled la identidad del proyecto no recibe el rol."
  }
}

run "no_foundry_means_no_role" {
  command = plan

  variables {
    online_eval_enabled = true
    foundry_enabled     = false
  }

  assert {
    condition     = length(azurerm_role_assignment.foundry_project_online_eval) == 0
    error_message = "Sin Foundry en el módulo no hay agente que evaluar."
  }
}

run "project_identity_can_run_the_rule" {
  command = plan

  variables {
    online_eval_enabled = true
  }

  assert {
    condition = (
      azurerm_role_assignment.foundry_project_online_eval[0].role_definition_name == "Foundry User"
      && azurerm_role_assignment.foundry_project_online_eval[0].principal_id == "00000000-0000-0000-0000-0000000000aa"
      && endswith(azurerm_role_assignment.foundry_project_online_eval[0].scope, "/accounts/aif-test")
    )
    error_message = "Foundry User para la identidad del proyecto, sobre la cuenta de Foundry."
  }
}
