# Pasada 8.P3: plan simulado (sin credenciales, sin red, sin coste) de la cuenta de Azure Language
# del detector de PII. `terraform validate` no evalúa los recursos con count = 0; este plan sí.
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
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-test/providers/Microsoft.CognitiveServices/accounts/lang-test"
    }
  }
}

mock_provider "azapi" {}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000003"
  budget_email    = "alertas@genaipocs.example"
}

run "language_disabled_by_default" {
  command = plan

  assert {
    condition     = length(azurerm_cognitive_account.language) == 0 && output.language_endpoint == null
    error_message = "Sin language_enabled no hay cuenta ni output."
  }
}

run "language_is_free_keyless_and_readable_by_the_deployer" {
  command = plan

  variables {
    language_enabled = true
  }

  assert {
    condition = (
      azurerm_cognitive_account.language[0].kind == "TextAnalytics"
      && azurerm_cognitive_account.language[0].sku_name == "F0"
      && azurerm_cognitive_account.language[0].local_auth_enabled == false
    )
    error_message = "Cuenta TextAnalytics F0 sin claves (solo Entra ID)."
  }

  assert {
    condition     = azurerm_cognitive_account.language[0].custom_subdomain_name == azurerm_cognitive_account.language[0].name
    error_message = "Entra ID exige subdominio propio."
  }

  assert {
    condition     = azurerm_role_assignment.me_language[0].role_definition_name == "Cognitive Services Language Reader"
    error_message = "Basta con Language Reader (analyze-text), no Cognitive Services User."
  }
}

run "language_sku_is_validated" {
  command = plan

  variables {
    language_enabled = true
    language_sku     = "S0"
  }

  expect_failures = [var.language_sku]
}
