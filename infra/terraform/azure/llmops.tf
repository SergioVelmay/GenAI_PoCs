# Pasada 12.P4, LLMOps en Azure: workspace de Azure ML como MLflow gestionado de los A/B (12.P3).
# Desactivado por defecto (llmops_enabled = false). Sin coste en reposo: el workspace Basic no
# cobra (solo el cómputo, que aquí no hay); almacenamiento, Key Vault y Log Analytics, céntimos.
# Output para LLMOPS__AZUREML_MLFLOW_URI.
#
# Los prompts de Foundry (12.P2) no necesitan nada nuevo: son prompt agents del proyecto, y quien
# publica ya tiene "Foundry User" sobre él (me_foundry_project en foundry.tf).
#
# Equivalencias: en AWS, la MLflow App serverless (llmops.tf del módulo de AWS), un único recurso;
# en GCP, Vertex AI Experiments, sin recursos. Azure ML pide un workspace con tres dependencias
# obligatorias (Storage, Key Vault y Application Insights): son propias, para poder borrarlas con
# el workspace sin tocar las de otras fases.

locals {
  llmops                = var.llmops_enabled ? 1 : 0
  azureml_storage_name  = replace("stml${local.caf_suffix}", "-", "")
  azureml_keyvault_name = replace("kvml${local.caf_suffix}", "-", "")
  # 14 A.11.4: una sola observabilidad por entorno. Con azureml_shared_observability (y el App
  # Insights principal), el workspace usa el principal y no crea el suyo ni su Log Analytics.
  # Cambiarlo en un workspace ya creado lo REEMPLAZA (se pierde el historial de MLflow): la 14 A
  # lo deja en false; los entornos nuevos nacen unificados.
  azureml_shared_appi = var.azureml_shared_observability && var.observability_enabled
  azureml_own_appi    = var.llmops_enabled && !local.azureml_shared_appi ? 1 : 0
}

# ---------- Dependencias obligatorias del workspace ----------

# Sin claves: el workspace accede con su identidad (storage_account_access_type = "Identity").
resource "azurerm_storage_account" "azureml" {
  count                           = local.llmops
  name                            = local.azureml_storage_name
  resource_group_name             = azurerm_resource_group.main.name
  location                        = azurerm_resource_group.main.location
  account_tier                    = "Standard" # Azure ML no admite Premium.
  account_replication_type        = "LRS"
  min_tls_version                 = "TLS1_2"
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = false
  tags                            = local.tags
}

# Azure ML guarda aquí los secretos de sus conexiones (aquí no hay ninguna). Con access policies,
# como en los ejemplos del provider: el servicio añade la del workspace al crearlo. Sin purge
# protection, para poder borrarlo y recrearlo con el mismo nombre (recurso efímero).
resource "azurerm_key_vault" "azureml" {
  count                      = local.llmops
  name                       = local.azureml_keyvault_name
  location                   = azurerm_resource_group.main.location
  resource_group_name        = azurerm_resource_group.main.name
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = false # Access policies; en azurerm 5.x hay que decirlo
  purge_protection_enabled   = false
  soft_delete_retention_days = 7
  tags                       = local.tags
}

# El tracking de MLflow no escribe telemetría aquí: el tope diario es solo un freno.
resource "azurerm_log_analytics_workspace" "azureml" {
  count                        = local.azureml_own_appi
  name                         = "log-mlw-${local.caf_suffix}"
  location                     = azurerm_resource_group.main.location
  resource_group_name          = azurerm_resource_group.main.name
  sku                          = "PerGB2018"
  retention_in_days            = 30
  daily_quota_gb               = 0.1
  local_authentication_enabled = false
  tags                         = local.tags
}

resource "azurerm_application_insights" "azureml" {
  count               = local.azureml_own_appi
  name                = "appi-mlw-${local.caf_suffix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  workspace_id        = azurerm_log_analytics_workspace.azureml[0].id
  application_type    = "other"
  tags                = local.tags
}

# ---------- Workspace ----------

resource "azurerm_machine_learning_workspace" "llmops" {
  count                         = local.llmops
  name                          = "mlw-${local.caf_suffix}"
  location                      = azurerm_resource_group.main.location
  resource_group_name           = azurerm_resource_group.main.name
  sku_name                      = "Basic"
  storage_account_id            = azurerm_storage_account.azureml[0].id
  storage_account_access_type   = "Identity"
  key_vault_id                  = azurerm_key_vault.azureml[0].id
  application_insights_id       = local.azureml_shared_appi ? azurerm_application_insights.main[0].id : azurerm_application_insights.azureml[0].id
  public_network_access_enabled = true # Se registra desde local; la red privada, en la fase 14.
  v1_legacy_mode_enabled        = false
  tags                          = local.tags

  identity {
    type = "SystemAssigned"
  }
}

# Los dos roles de datos que necesita el workspace sobre su Storage con acceso por identidad
# (Storage Blob Data Contributor y Storage File Data Privileged Contributor) los crea Azure ML
# al crear el workspace. Declararlos aquí dio `409 RoleAssignmentExists` en el primer `apply`
# (14 A.8): no se gestionan en Terraform y se borran con el Storage.

# Quien despliega registra los A/B desde local (`experiment run --tracker azureml`, Entra ID).
# "AzureML Data Scientist": experimentos, runs y métricas, sin gestionar el workspace ni sus roles.
resource "azurerm_role_assignment" "me_azureml" {
  count                = local.llmops
  scope                = azurerm_machine_learning_workspace.llmops[0].id
  role_definition_name = "AzureML Data Scientist"
  principal_id         = data.azurerm_client_config.current.object_id
}
