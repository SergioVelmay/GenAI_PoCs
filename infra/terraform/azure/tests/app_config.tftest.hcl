# 14 A.11: plan simulado (sin credenciales, sin red, sin coste) de la configuración del entorno:
# App Configuration solo con Entra ID, Key Vault en modo RBAC y las claves que publica Terraform.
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

  mock_resource "azurerm_resource_group" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev"
    }
  }

  mock_resource "azurerm_storage_account" {
    override_during = plan
    defaults = {
      id                    = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.Storage/storageAccounts/stgenaipocsdevswc001"
      primary_blob_endpoint = "https://stgenaipocsdevswc001.blob.core.windows.net/"
    }
  }

  mock_resource "azurerm_app_configuration" {
    override_during = plan
    defaults = {
      id       = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.AppConfiguration/configurationStores/appcs-genaipocs-dev-swc-001"
      endpoint = "https://appcs-genaipocs-dev-swc-001.azconfig.io"
    }
  }

  mock_resource "azurerm_key_vault" {
    override_during = plan
    defaults = {
      id        = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.KeyVault/vaults/kv-genaipocs-dev-swc-001"
      vault_uri = "https://kv-genaipocs-dev-swc-001.vault.azure.net/"
    }
  }

  mock_resource "azurerm_cognitive_account" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.CognitiveServices/accounts/aif-genaipocs-dev-swc-001"
    }
  }

  mock_resource "azurerm_cognitive_account_project" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.CognitiveServices/accounts/aif-genaipocs-dev-swc-001/projects/proj-genaipocs-dev"
    }
  }
}

mock_provider "azapi" {}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000003"
  budget_email    = "alertas@genaipocs.example"
}

run "disabled_by_default" {
  command = plan

  assert {
    condition     = length(azurerm_app_configuration.main) == 0 && length(azurerm_key_vault.main) == 0
    error_message = "Sin app_config_enabled no hay ni App Configuration ni Key Vault."
  }

  assert {
    condition     = length(azurerm_app_configuration_key.values) == 0 && length(azurerm_app_configuration_key.secrets) == 0
    error_message = "Sin app_config_enabled no se publica ninguna clave."
  }
}

run "entra_only_and_infra_keys" {
  command = plan

  variables {
    app_config_enabled = true
    foundry_enabled    = true
    app_config_values = {
      "AZURE_SEARCH:INDEX_NAME" = "knowledge"
      "LLM_PROVIDER"            = "simulated"
    }
    app_config_secret_refs = {
      "LANGFUSE:SECRET_KEY" = "langfuse-secret-key"
    }
  }

  assert {
    condition     = azurerm_app_configuration.main[0].local_auth_enabled == false && azurerm_app_configuration.main[0].sku == "free"
    error_message = "App Configuration Free y solo con Entra ID (sin connection strings)."
  }

  assert {
    condition     = azurerm_key_vault.main[0].rbac_authorization_enabled == true && azurerm_key_vault.main[0].name == "kv-genaipocs-dev-swc-001"
    error_message = "Key Vault en modo RBAC y con el nombre CAF."
  }

  assert {
    condition     = azurerm_app_configuration.main[0].tags["layer"] == "base" && azurerm_key_vault.main[0].tags["layer"] == "base"
    error_message = "Coste ~0 en reposo: capa base (el barrido no los borra)."
  }

  assert {
    condition = alltrue([
      for k in ["ENVIRONMENT", "SERVICE_BUS:FULLY_QUALIFIED_NAMESPACE", "AZURE_SEARCH:ENDPOINT", "AZURE_OPENAI:ENDPOINT", "AZURE_OPENAI:CHAT_DEPLOYMENT", "FOUNDRY_IQ:PROJECT_ENDPOINT"] :
      contains(keys(azurerm_app_configuration_key.values), k)
    ])
    error_message = "Terraform publica las claves de lo activado."
  }

  assert {
    condition     = !contains(keys(azurerm_app_configuration_key.values), "POSTGRES:HOST") && !contains(keys(azurerm_app_configuration_key.values), "COSMOS:ENDPOINT")
    error_message = "Lo desactivado no publica claves."
  }

  assert {
    condition     = azurerm_app_configuration_key.values["AZURE_OPENAI:ENDPOINT"].value == "https://aif-genaipocs-dev-swc-001.openai.azure.com/"
    error_message = "El endpoint de inferencia sale del nombre CAF de la cuenta de Foundry."
  }

  assert {
    condition     = azurerm_app_configuration_key.values["LLM_PROVIDER"].value == "simulated" && azurerm_app_configuration_key.values["AZURE_SEARCH:INDEX_NAME"].value == "knowledge"
    error_message = "Las claves de la aplicación pisan a las de la infraestructura."
  }

  assert {
    condition     = azurerm_app_configuration_key.values["ENVIRONMENT"].label == null && azurerm_app_configuration_key.values["ENVIRONMENT"].type == "kv"
    error_message = "Sin etiqueta: el valor del entorno."
  }

  assert {
    condition     = azurerm_app_configuration_key.secrets["LANGFUSE:SECRET_KEY"].type == "vault" && azurerm_app_configuration_key.secrets["LANGFUSE:SECRET_KEY"].vault_key_reference == "https://kv-genaipocs-dev-swc-001.vault.azure.net/secrets/langfuse-secret-key"
    error_message = "Los secretos son referencias sin versión a Key Vault, nunca el valor."
  }
}

run "keys_follow_env_var_names" {
  command = plan

  variables {
    app_config_enabled = true
    app_config_values  = { "azure_search.index_name" = "knowledge" }
  }

  expect_failures = [var.app_config_values]
}
