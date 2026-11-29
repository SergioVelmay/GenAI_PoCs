# Pasada 7.P: plan simulado (sin credenciales, sin red, sin coste) de los permisos de la memoria
# de Foundry. `terraform validate` no evalúa los recursos con count = 0; este plan sí.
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
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-test/providers/Microsoft.CognitiveServices/accounts/aif-test"
    }
  }

  # La identidad del proyecto se conoce tras el apply: `override_during = plan` la fija en el plan.
  mock_resource "azurerm_cognitive_account_project" {
    override_during = plan
    defaults = {
      # Con valores fijos en el plan, el id también debe ser de ARM (es el scope de otro rol).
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

run "memory_disabled_by_default" {
  command = plan

  assert {
    condition     = length(azurerm_role_assignment.foundry_project_memory_models) == 0 && output.foundry_memory_store == null
    error_message = "Sin foundry_memory_enabled no hay rol ni output."
  }
}

run "project_identity_can_call_the_store_models" {
  command = plan

  variables {
    foundry_memory_enabled = true
  }

  assert {
    condition     = azurerm_role_assignment.foundry_project_memory_models[0].role_definition_name == "Cognitive Services OpenAI User"
    error_message = "El servicio de memoria necesita inferencia con la identidad del proyecto (sin el rol, 401)."
  }

  assert {
    condition     = azurerm_role_assignment.foundry_project_memory_models[0].principal_id == "00000000-0000-0000-0000-0000000000aa"
    error_message = "El rol es para la identidad del proyecto, no para quien despliega."
  }

  assert {
    condition     = output.foundry_memory_store == "genaipocs-preferences"
    error_message = "El output da FOUNDRY_MEMORY__STORE con el valor por defecto de Settings."
  }
}

run "external_project_without_identity_gets_no_role" {
  command = plan

  variables {
    foundry_enabled        = false
    foundry_memory_enabled = true
  }

  assert {
    condition     = length(azurerm_role_assignment.foundry_project_memory_models) == 0
    error_message = "Sin proyecto (propio o externo) no hay a quién dar el rol."
  }
}
