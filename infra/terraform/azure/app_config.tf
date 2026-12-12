# Fase 14 A.11: configuración y secretos del entorno. Desactivado por defecto (app_config_enabled).
#
#   Terraform ─▶ App Configuration (un almacén por entorno: appcs-<carga>-<entorno>-…)
#                  ├─ claves de la infraestructura (endpoints, despliegues, colas): las publica
#                  │  este fichero al crear cada recurso; nadie las copia a mano.
#                  ├─ claves de la aplicación (app_config_values: índice, esfuerzo de razonamiento…)
#                  └─ referencias a Key Vault (app_config_secret_refs) ─▶ Key Vault (kv-…)
#   apps y scripts ─▶ leen con su identidad (Entra ID): solo necesitan APP_CONFIG__ENDPOINT.
#
# Nombres de clave = variables de entorno con ":" en lugar de "__" (AZURE_SEARCH:ENDPOINT =
# AZURE_SEARCH__ENDPOINT), la convención jerárquica de App Configuration. Sin etiqueta = valor del
# entorno; las etiquetas (app_config_label) quedan para variantes (p. ej. las configuraciones A y B
# de la 14 A.2).
#
# Key Vault guarda solo lo que no puede ser Entra ID (secreto de Langfuse, OAuth de partners,
# claves de otras nubes). Los valores no pasan por Terraform (acabarían en el estado): se escriben
# con `az keyvault secret set` y aquí solo va la referencia sin versión (siempre la última).
#
# Coste en reposo ~0 €: App Configuration Free (1 por suscripción, 1000 peticiones al día, sin
# réplicas ni soft delete) y Key Vault Standard (pago por operación, céntimos). Es capa base.
# Equivalencias: AWS Parameter Store o AppConfig + Secrets Manager; GCP Parameter Manager + Secret
# Manager (diseño en docs/fase-14-a-azure-creditos.md, 14 A.11).

locals {
  app_config = var.app_config_enabled ? 1 : 0
  # Key Vault: nombre global, 3-24 caracteres.
  key_vault_name = "kv-${local.caf_suffix}"

  # Claves que salen de la infraestructura, solo de lo que está activado.
  app_config_infra_keys = merge(
    {
      "ENVIRONMENT"                           = var.environment
      "LLM_PROVIDER"                          = "azure"
      "SERVICE_BUS:FULLY_QUALIFIED_NAMESPACE" = "${azurerm_servicebus_namespace.main.name}.servicebus.windows.net"
      # Estable aunque AI Search esté borrado (search_enabled = false): el nombre no cambia.
      "AZURE_SEARCH:ENDPOINT"             = "https://${local.search_name}.search.windows.net"
      "AZURE_MANAGED:STORAGE_ACCOUNT_URL" = azurerm_storage_account.docs.primary_blob_endpoint
      "AZURE_MANAGED:STORAGE_RESOURCE_ID" = azurerm_storage_account.docs.id
    },
    var.foundry_enabled ? {
      "AZURE_OPENAI:ENDPOINT"              = "https://${local.foundry_subdomain}.openai.azure.com/"
      "AZURE_OPENAI:CHAT_DEPLOYMENT"       = var.foundry_models.chat.name
      "AZURE_OPENAI:CHEAP_CHAT_DEPLOYMENT" = var.foundry_models.cheap_chat.name
      "AZURE_OPENAI:EMBEDDING_DEPLOYMENT"  = var.foundry_models.embedding.name
      "AZURE_OPENAI:JUDGE_DEPLOYMENT"      = var.foundry_models.judge.name
      "FOUNDRY_IQ:PROJECT_ENDPOINT"        = "https://${local.foundry_subdomain}.services.ai.azure.com/api/projects/${azurerm_cognitive_account_project.main[0].name}"
      "FOUNDRY_IQ:PROJECT_RESOURCE_ID"     = azurerm_cognitive_account_project.main[0].id
    } : {},
    var.foundry_enabled && var.model_router_enabled ? {
      "AZURE_OPENAI:ROUTER_DEPLOYMENT" = var.model_router.name
    } : {},
    var.foundry_memory_enabled ? { "FOUNDRY_MEMORY:STORE" = var.foundry_memory_store } : {},
    var.content_safety_enabled ? {
      "CONTENT_SAFETY:ENDPOINT" = azurerm_cognitive_account.content_safety[0].endpoint
    } : {},
    var.language_enabled ? {
      "AZURE_LANGUAGE:ENDPOINT" = azurerm_cognitive_account.language[0].endpoint
    } : {},
    var.document_parsing_enabled ? {
      "DOCUMENTS:AZURE_ENDPOINT" = azurerm_cognitive_account.document_intelligence[0].endpoint
    } : {},
    var.document_events_enabled ? {
      "DOCUMENTS:BLOB_ACCOUNT_URL" = azurerm_storage_account.docs.primary_blob_endpoint
      "DOCUMENTS:BLOB_CONTAINER"   = azurerm_storage_container.documents[0].name
    } : {},
    var.event_log_enabled ? {
      "KAFKA:BOOTSTRAP_SERVERS" = "${azurerm_eventhub_namespace.log[0].name}.servicebus.windows.net:9093"
      "KAFKA:SECURITY_PROTOCOL" = "SASL_SSL"
      "KAFKA:SASL_MECHANISM"    = "OAUTHBEARER"
      "KAFKA:OAUTH_PROVIDER"    = "azure"
    } : {},
    var.vector_db_enabled ? {
      "POSTGRES:HOST"     = azurerm_postgresql_flexible_server.vector_db[0].fqdn
      "POSTGRES:DATABASE" = azurerm_postgresql_flexible_server_database.genaipocs[0].name
      # Quien se conecta con su token de Entra ID: hoy el administrador (pruebas desde el equipo);
      # cuando haya apps en la nube (14 B), el nombre de su identidad gestionada.
      "POSTGRES:USER" = var.vector_db_admin_principal_name
      "POSTGRES:AUTH" = "azure"
      "POSTGRES:SSL"  = "require"
    } : {},
    var.cosmos_enabled ? {
      "COSMOS:ENDPOINT"  = azurerm_cosmosdb_account.knowledge[0].endpoint
      "COSMOS:EMULATOR"  = "false"
      "COSMOS:DATABASE"  = azurerm_cosmosdb_sql_database.genaipocs[0].name
      "COSMOS:CONTAINER" = azapi_resource.cosmos_container[0].name
    } : {},
    var.sweeper_enabled ? {
      "SWEEPER:KILL_RATIO" = tostring(var.sweeper_budget_kill_ratio)
    } : {},
    var.llmops_enabled ? {
      "LLMOPS:AZUREML_MLFLOW_URI" = format(
        "azureml://%s.api.azureml.ms/mlflow/v1.0%s",
        azurerm_machine_learning_workspace.llmops[0].location,
        azurerm_machine_learning_workspace.llmops[0].id,
      )
    } : {},
  )

  # Las de la aplicación pisan a las de la infraestructura (p. ej. otro LLM_PROVIDER).
  app_config_keys = var.app_config_enabled ? merge(local.app_config_infra_keys, var.app_config_values) : {}
}

resource "azurerm_app_configuration" "main" {
  count               = local.app_config
  name                = "appcs-${local.caf_suffix}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  sku                 = var.app_config_sku
  # Solo Entra ID: sin connection strings (Endpoint=…;Id=…;Secret=…).
  local_auth_enabled = false
  # Free no admite purge protection ni soft delete; Standard, sí (7 días, para poder recrearlo).
  purge_protection_enabled   = false
  soft_delete_retention_days = var.app_config_sku == "free" ? null : 7
  tags                       = local.tags

  lifecycle {
    precondition {
      condition     = length("appcs-${local.caf_suffix}") <= 50
      error_message = "El nombre de App Configuration admite 50 caracteres como máximo."
    }
  }
}

# Key Vault en modo RBAC (sin access policies), como el resto del repo. Sin purge protection para
# poder borrarlo y recrearlo con el mismo nombre en el laboratorio; en un entorno con datos de
# clientes, purge protection activado (y no se podría borrar en 7-90 días).
resource "azurerm_key_vault" "main" {
  count                      = local.app_config
  name                       = local.key_vault_name
  location                   = azurerm_resource_group.main.location
  resource_group_name        = azurerm_resource_group.main.name
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  purge_protection_enabled   = false
  soft_delete_retention_days = 7
  tags                       = local.tags

  lifecycle {
    precondition {
      condition     = length(local.key_vault_name) <= 24
      error_message = "El nombre de Key Vault admite 24 caracteres como máximo: acorta var.project o var.environment."
    }
  }
}

# ---------- Permisos: quien despliega escribe; las apps (14 A.11.3) solo leen ----------

resource "azurerm_role_assignment" "me_app_config" {
  count                = local.app_config
  scope                = azurerm_app_configuration.main[0].id
  role_definition_name = "App Configuration Data Owner"
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "azurerm_role_assignment" "me_key_vault" {
  count                = local.app_config
  scope                = azurerm_key_vault.main[0].id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}

# ---------- Claves ----------
# Terraform escribe en el plano de datos con la identidad de quien despliega (rol de arriba). La
# asignación puede tardar unos minutos en propagarse: si el primer apply da 403 en las claves,
# basta con otro plan y apply.

resource "azurerm_app_configuration_key" "values" {
  for_each               = local.app_config_keys
  configuration_store_id = azurerm_app_configuration.main[0].id
  key                    = each.key
  label                  = var.app_config_label == "" ? null : var.app_config_label
  value                  = each.value
  type                   = "kv"

  depends_on = [azurerm_role_assignment.me_app_config]
}

resource "azurerm_app_configuration_key" "secrets" {
  for_each               = var.app_config_enabled ? var.app_config_secret_refs : {}
  configuration_store_id = azurerm_app_configuration.main[0].id
  key                    = each.key
  label                  = var.app_config_label == "" ? null : var.app_config_label
  type                   = "vault"
  # Sin versión: la app recibe siempre la última (rotar = `az keyvault secret set`, sin apply).
  vault_key_reference = "${azurerm_key_vault.main[0].vault_uri}secrets/${each.value}"

  depends_on = [azurerm_role_assignment.me_app_config]
}
