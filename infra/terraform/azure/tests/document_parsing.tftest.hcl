# Pasada 3.P3: plan simulado (sin credenciales, sin red, sin coste) de la cuenta de Document
# Intelligence del parser del indexer. `terraform validate` no evalúa los recursos con count = 0.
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
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-test/providers/Microsoft.CognitiveServices/accounts/di-test"
    }
  }
}

mock_provider "azapi" {}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000003"
  budget_email    = "alertas@genaipocs.example"
}

run "document_parsing_disabled_by_default" {
  command = plan

  assert {
    condition     = length(azurerm_cognitive_account.document_intelligence) == 0 && output.document_intelligence_endpoint == null
    error_message = "Sin document_parsing_enabled no hay cuenta ni output."
  }
}

run "document_intelligence_is_free_keyless_and_usable_by_the_deployer" {
  command = plan

  variables {
    document_parsing_enabled = true
  }

  assert {
    condition = (
      azurerm_cognitive_account.document_intelligence[0].kind == "FormRecognizer"
      && azurerm_cognitive_account.document_intelligence[0].sku_name == "F0"
      && azurerm_cognitive_account.document_intelligence[0].local_auth_enabled == false
    )
    error_message = "Cuenta FormRecognizer F0 sin claves (solo Entra ID)."
  }

  assert {
    condition = (
      azurerm_cognitive_account.document_intelligence[0].custom_subdomain_name == azurerm_cognitive_account.document_intelligence[0].name
      && azurerm_cognitive_account.document_intelligence[0].location == "swedencentral"
    )
    error_message = "Entra ID exige subdominio propio; misma región que el resto del módulo."
  }

  assert {
    condition     = azurerm_role_assignment.me_document_intelligence[0].role_definition_name == "Cognitive Services User"
    error_message = "Analizar documentos exige Cognitive Services User (no hay rol de lectura propio de Document Intelligence)."
  }
}

run "document_intelligence_sku_is_validated" {
  command = plan

  variables {
    document_parsing_enabled  = true
    document_intelligence_sku = "S"
  }

  expect_failures = [var.document_intelligence_sku]
}
