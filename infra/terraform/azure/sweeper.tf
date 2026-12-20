# Fase 14 A.9: red de seguridad de costes. Desactivada por defecto (sweeper_enabled).
#
#   etiquetas de Terraform (layer = base | ephemeral, expires_on) ─▶ barrido cada hora
#   (services/cloud_sweeper en Flex Consumption) ─▶ borra lo efímero caducado y, si el gasto del
#   presupuesto pasa de sweeper_budget_kill_ratio, toda la capa efímera. Nunca la base.
#
# La "acción del presupuesto" es un sondeo y no una acción del action group: la acción de
# Functions guarda la URL con la clave de la función (secreto en el estado y en el action group).
# Aquí la identidad del barrido lee currentSpend del presupuesto; mismo retraso (los datos de coste
# tardan 8-24 h), sin endpoint de entrada ni secretos.
#
# Coste en reposo ~0 €: Flex Consumption sin "always ready" (24 ejecuciones al día dentro de la
# cuota gratuita) y un Storage sin claves con solo los bloqueos del temporizador. Es capa base.

locals {
  sweeper              = var.sweeper_enabled ? 1 : 0
  sweeper_name         = "func-swp-${local.caf_suffix}"
  sweeper_storage_name = replace("stswp${local.caf_suffix}", "-", "")
  sweeper_apply_flag   = "sweeper-apply"
  sweeper_app_config   = var.sweeper_enabled && var.app_config_enabled ? 1 : 0
}

# ---------- Rol propio: leer y borrar en el grupo, nada de permisos ni del grupo ----------
# Contributor permitiría también escribir (cambiar la configuración de cualquier recurso) y
# borrar asignaciones de roles o bloqueos. El barrido solo necesita listar, leer el presupuesto y
# borrar recursos sueltos.

resource "azurerm_role_definition" "sweeper" {
  count       = local.sweeper
  name        = "Genaipocs Sweeper (${local.name})"
  scope       = azurerm_resource_group.main.id
  description = "Lista y borra recursos del grupo (red de seguridad de costes, fase 14 A.9). Sin permisos sobre roles, bloqueos ni el propio grupo."

  permissions {
    actions = ["*/read", "*/delete"]
    not_actions = [
      "Microsoft.Authorization/*",
      "Microsoft.Resources/subscriptions/resourceGroups/delete",
    ]
  }

  assignable_scopes = [azurerm_resource_group.main.id]
}

resource "azurerm_user_assigned_identity" "sweeper" {
  count               = local.sweeper
  name                = "id-swp-${local.caf_suffix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

resource "azurerm_role_assignment" "sweeper" {
  count              = local.sweeper
  scope              = azurerm_resource_group.main.id
  role_definition_id = azurerm_role_definition.sweeper[0].role_definition_resource_id
  principal_id       = azurerm_user_assigned_identity.sweeper[0].principal_id
}

# ---------- Almacenamiento propio (paquete y bloqueos del temporizador), sin claves ----------

resource "azurerm_storage_account" "sweeper" {
  count                           = local.sweeper
  name                            = local.sweeper_storage_name
  resource_group_name             = azurerm_resource_group.main.name
  location                        = azurerm_resource_group.main.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  min_tls_version                 = "TLS1_2"
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = false
  tags                            = local.tags
}

resource "azurerm_storage_container" "sweeper_package" {
  count                 = local.sweeper
  name                  = "app-package"
  storage_account_id    = azurerm_storage_account.sweeper[0].id
  container_access_type = "private"
}

# El host guarda en blobs los bloqueos del temporizador (una sola ejecución aunque haya varias
# instancias) y usa colas y tablas para su estado interno.
resource "azurerm_role_assignment" "sweeper_storage" {
  for_each = var.sweeper_enabled ? toset([
    "Storage Blob Data Owner",
    "Storage Queue Data Contributor",
    "Storage Table Data Contributor",
  ]) : toset([])
  scope                = azurerm_storage_account.sweeper[0].id
  role_definition_name = each.value
  principal_id         = azurerm_user_assigned_identity.sweeper[0].principal_id
}

resource "azurerm_role_assignment" "sweeper_appi_publisher" {
  count                = var.sweeper_enabled && var.observability_enabled ? 1 : 0
  scope                = azurerm_application_insights.main[0].id
  role_definition_name = "Monitoring Metrics Publisher"
  principal_id         = azurerm_user_assigned_identity.sweeper[0].principal_id
}

# ---------- Function App en Flex Consumption ----------

resource "azurerm_service_plan" "sweeper" {
  count               = local.sweeper
  name                = "asp-swp-${local.caf_suffix}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  os_type             = "Linux"
  sku_name            = "FC1"
  tags                = local.tags
}

resource "azurerm_function_app_flex_consumption" "sweeper" {
  count               = local.sweeper
  name                = local.sweeper_name
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  service_plan_id     = azurerm_service_plan.sweeper[0].id

  storage_container_type            = "blobContainer"
  storage_container_endpoint        = "${azurerm_storage_account.sweeper[0].primary_blob_endpoint}${azurerm_storage_container.sweeper_package[0].name}"
  storage_authentication_type       = "UserAssignedIdentity"
  storage_user_assigned_identity_id = azurerm_user_assigned_identity.sweeper[0].id

  runtime_name           = "python"
  runtime_version        = "3.12"
  instance_memory_in_mb  = 512
  maximum_instance_count = 1 # Un barrido a la vez.

  https_only                                     = true
  webdeploy_publish_basic_authentication_enabled = false
  # Sin HTTP propio: solo el temporizador (y la API de administración, con la clave maestra).
  public_network_access_enabled = true
  tags                          = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.sweeper[0].id]
  }

  app_settings = merge(
    {
      AzureWebJobsStorage              = ""
      AzureWebJobsStorage__accountName = azurerm_storage_account.sweeper[0].name
      AzureWebJobsStorage__credential  = "managedidentity"
      AzureWebJobsStorage__clientId    = azurerm_user_assigned_identity.sweeper[0].client_id
      SWEEPER_SCHEDULE                 = var.sweeper_schedule
      SWEEPER__SUBSCRIPTION_ID         = data.azurerm_client_config.current.subscription_id
      SWEEPER__RESOURCE_GROUP          = azurerm_resource_group.main.name
      SWEEPER__BUDGET_NAME             = azurerm_consumption_budget_resource_group.monthly.name
      # 14 A.11: con App Configuration, referencia de plataforma (la resuelve el host al arrancar,
      # sin código; sin refresco hasta el siguiente reinicio).
      SWEEPER__KILL_RATIO = var.app_config_enabled ? "@Microsoft.AppConfiguration(Endpoint=${azurerm_app_configuration.main[0].endpoint}; Key=SWEEPER:KILL_RATIO)" : tostring(var.sweeper_budget_kill_ratio)
      SWEEPER__APPLY      = tostring(var.sweeper_apply)
      SWEEPER__CLIENT_ID  = azurerm_user_assigned_identity.sweeper[0].client_id
    },
    # 14 A.11: interruptor del modo borrado (feature flag), leído en cada ejecución.
    var.app_config_enabled ? {
      SWEEPER__APP_CONFIG_ENDPOINT = azurerm_app_configuration.main[0].endpoint
      SWEEPER__APPLY_FLAG          = local.sweeper_apply_flag
    } : {},
    var.observability_enabled ? {
      APPLICATIONINSIGHTS_AUTHENTICATION_STRING = "ClientId=${azurerm_user_assigned_identity.sweeper[0].client_id};Authorization=AAD"
    } : {},
  )

  site_config {
    minimum_tls_version                    = "1.3" # S.6: el máximo que admite el proveedor
    application_insights_connection_string = var.observability_enabled ? azurerm_application_insights.main[0].connection_string : null
  }

  depends_on = [azurerm_role_assignment.sweeper_storage, azurerm_role_assignment.sweeper]

  lifecycle {
    # Sin ignore_changes de AzureWebJobsStorage: ver case_review.tf (14 A.9).
    precondition {
      condition     = length(local.sweeper_name) <= 32
      error_message = "El nombre de la Function App del barrido pasa de 32 caracteres."
    }
  }
}

# ---------- 14 A.11: configuración desde App Configuration ----------
# Dos formas de leerla, una de cada en el barrido:
#   - referencia de plataforma (SWEEPER__KILL_RATIO): el host la resuelve al arrancar, sin código;
#     política que cambia por PR (Terraform es el dueño del valor).
#   - feature flag leído por el código en cada ejecución (sweeper-apply): interruptor de
#     operación que se cambia en el portal o con `az appconfig feature enable|disable`, sin
#     redesplegar; Terraform solo lo crea (ignore_changes del estado).

resource "azurerm_role_assignment" "sweeper_app_config" {
  count                = local.sweeper_app_config
  scope                = azurerm_app_configuration.main[0].id
  role_definition_name = "App Configuration Data Reader"
  principal_id         = azurerm_user_assigned_identity.sweeper[0].principal_id
}

# Las referencias usan la identidad del sistema salvo que `keyVaultReferenceIdentity` diga otra
# (vale también para App Configuration). azurerm 5.16 sigue sin exponerla en Flex Consumption.
resource "azapi_update_resource" "sweeper_reference_identity" {
  count       = local.sweeper_app_config
  type        = "Microsoft.Web/sites@2025-03-01"
  resource_id = azurerm_function_app_flex_consumption.sweeper[0].id

  body = {
    properties = {
      keyVaultReferenceIdentity = azurerm_user_assigned_identity.sweeper[0].id
    }
  }

  depends_on = [azurerm_role_assignment.sweeper_app_config]
}

resource "azurerm_app_configuration_feature" "sweeper_apply" {
  count                  = local.sweeper_app_config
  configuration_store_id = azurerm_app_configuration.main[0].id
  name                   = local.sweeper_apply_flag
  description            = "Modo borrado del barrido de costes (14 A.9). Apagado = simulacro: solo deja en el log lo que borraría."
  enabled                = var.sweeper_apply

  lifecycle {
    # Terraform lo crea con sweeper_apply; después manda quien opera.
    ignore_changes = [enabled]
  }

  depends_on = [azurerm_role_assignment.me_app_config]
}
