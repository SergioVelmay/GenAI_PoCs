# Pasada 12.P4: plan simulado (sin credenciales, sin red, sin coste) del workspace de Azure ML que
# hace de MLflow gestionado. `terraform validate` no evalúa los recursos con count = 0; este plan sí.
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

  # Ids con la forma que valida el proveedor (dependencias del workspace y ámbitos de los roles).
  mock_resource "azurerm_storage_account" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.Storage/storageAccounts/stmlgenaipocsdevswc001"
    }
  }

  mock_resource "azurerm_key_vault" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.KeyVault/vaults/kvmlgenaipocsdevswc001"
    }
  }

  mock_resource "azurerm_log_analytics_workspace" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.OperationalInsights/workspaces/log-mlw-genaipocs-dev-swc-001"
    }
  }

  mock_resource "azurerm_application_insights" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.Insights/components/appi-mlw-genaipocs-dev-swc-001"
    }
  }

  mock_resource "azurerm_machine_learning_workspace" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.MachineLearningServices/workspaces/mlw-genaipocs-dev-swc-001"
      # Bloque configurado: el mock rellena sus atributos calculados con un objeto, no una lista.
      identity = { principal_id = "00000000-0000-0000-0000-000000000006", tenant_id = "00000000-0000-0000-0000-000000000001" }
    }
  }
}

mock_provider "azapi" {}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000003"
  budget_email    = "alertas@genaipocs.example"
}

run "llmops_disabled_by_default" {
  command = plan

  assert {
    condition = (
      length(azurerm_machine_learning_workspace.llmops) == 0
      && output.azureml_mlflow_tracking_uri == null
    )
    error_message = "Sin llmops_enabled no hay workspace, dependencias, roles ni output."
  }
}

run "workspace_is_basic_keyless_and_with_caf_names" {
  command = plan

  variables {
    llmops_enabled = true
  }

  assert {
    condition = (
      azurerm_machine_learning_workspace.llmops[0].name == "mlw-genaipocs-dev-swc-001"
      && azurerm_storage_account.azureml[0].name == "stmlgenaipocsdevswc001"
      && azurerm_key_vault.azureml[0].name == "kvmlgenaipocsdevswc001"
    )
    error_message = "Nombres CAF; Storage y Key Vault sin guiones y con 24 caracteres como mucho."
  }

  assert {
    condition = (
      azurerm_machine_learning_workspace.llmops[0].sku_name == "Basic"
      && azurerm_machine_learning_workspace.llmops[0].storage_account_access_type == "Identity"
      && azurerm_storage_account.azureml[0].shared_access_key_enabled == false
    )
    error_message = "Workspace Basic (sin cómputo) y almacenamiento sin claves, con la identidad del workspace."
  }

  assert {
    condition = (
      azurerm_role_assignment.me_azureml[0].role_definition_name == "AzureML Data Scientist"
      && azurerm_role_assignment.me_azureml[0].principal_id == "00000000-0000-0000-0000-000000000002"
    )
    error_message = "Quien despliega registra runs, sin gestionar el workspace."
  }

  assert {
    condition     = output.azureml_mlflow_tracking_uri == "azureml://swedencentral.api.azureml.ms/mlflow/v1.0/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.MachineLearningServices/workspaces/mlw-genaipocs-dev-swc-001"
    error_message = "La URI azureml:// que lee azureml_rest_uri (región del workspace + id de ARM)."
  }
}

run "one_observability_per_environment" {
  command = plan

  variables {
    llmops_enabled        = true
    observability_enabled = true
  }

  assert {
    condition     = length(azurerm_application_insights.azureml) == 0 && length(azurerm_log_analytics_workspace.azureml) == 0
    error_message = "14 A.11.4: con el App Insights principal, Azure ML no crea el suyo ni su Log Analytics."
  }

  assert {
    condition     = azurerm_machine_learning_workspace.llmops[0].application_insights_id == azurerm_application_insights.main[0].id
    error_message = "El workspace usa el App Insights principal."
  }
}

run "existing_workspace_keeps_its_own_observability" {
  command = plan

  variables {
    llmops_enabled               = true
    observability_enabled        = true
    azureml_shared_observability = false
  }

  assert {
    condition     = length(azurerm_application_insights.azureml) == 1 && length(azurerm_log_analytics_workspace.azureml) == 1
    error_message = "Con azureml_shared_observability = false (la 14 A), el workspace conserva los suyos: cambiarlo lo reemplazaría."
  }
}
