# 14 A.8: plan simulado (sin credenciales, sin red, sin coste) de Foundry Tracing: la conexión del
# proyecto de Foundry con Application Insights, solo con observabilidad y Foundry encendidos.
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

  mock_resource "azurerm_application_insights" {
    override_during = plan
    defaults = {
      id                = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-test/providers/Microsoft.Insights/components/appi-test"
      connection_string = "InstrumentationKey=00000000-0000-0000-0000-000000000009"
    }
  }
}

mock_provider "azapi" {}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000003"
  budget_email    = "alertas@genaipocs.example"
  foundry_enabled = true
}

run "tracing_disabled_by_default" {
  command = plan

  variables {
    observability_enabled = true
  }

  assert {
    condition     = length(azapi_resource.foundry_tracing) == 0
    error_message = "Sin foundry_tracing_enabled no hay conexión."
  }

  assert {
    condition     = azurerm_application_insights.main[0].local_authentication_enabled == false
    error_message = "Application Insights solo con Entra ID por defecto (las claves, solo para pruebas)."
  }
}

run "tracing_needs_observability" {
  command = plan

  variables {
    foundry_tracing_enabled = true
  }

  assert {
    condition     = length(azapi_resource.foundry_tracing) == 0
    error_message = "Sin Application Insights no hay a dónde conectar el proyecto."
  }
}

run "project_connects_to_application_insights" {
  command = plan

  variables {
    observability_enabled   = true
    foundry_tracing_enabled = true
  }

  assert {
    condition = (
      azapi_resource.foundry_tracing[0].parent_id == azurerm_cognitive_account_project.main[0].id
      && azapi_resource.foundry_tracing[0].body.properties.category == "AppInsights"
      && azapi_resource.foundry_tracing[0].body.properties.target == azurerm_application_insights.main[0].id
      && !can(azapi_resource.foundry_tracing[0].body.properties.credentials)
    )
    error_message = "Conexión AppInsights del proyecto, con la connection string fuera de body (sensitive_body)."
  }
}
