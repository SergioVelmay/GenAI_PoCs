# Pasada 9.P3: la espera humana con SLA de la 9.P2 (services/review_functions) en Azure Functions
# Flex Consumption con Durable Functions sobre Azure Storage. Desactivado por defecto
# (case_review_enabled). Mismo flujo que Step Functions (AWS) y Workflows (GCP):
#
#   case.outcomes ─disparador (solo pending_approval)─▶ orquestación por caso ─▶ case.review_requests
#   POST /api/reviews/{case_id} (operaciones) ─raise_event─▶ orquestación ─▶ case.reviews (decisión
#   o sla_expired) ─▶ ReviewHandler (dominio)
#
# Coste en reposo ~0 €: Flex Consumption escala a cero (sin "always ready") y tiene una cuota
# gratuita mensual; Durable sobre Azure Storage solo paga transacciones de colas y tablas y Service
# Bus Basic, por operación. Medido en la 14 A: el sondeo de Durable cuesta 0,03 €/día sin ningún
# caso (~1 € al mes), así que es capa efímera desde la 14 B.6 (el barrido la borra al caducar). Las
# colas son del namespace de la capa base y no llevan etiquetas. Sin claves: el almacenamiento no admite claves de
# cuenta y todas las conexiones usan la identidad gestionada asignada por el usuario.

locals {
  case_review = var.case_review_enabled ? 1 : 0

  # Nombres de las colas = nombres de los temas del dominio (el adaptador de Service Bus no los
  # traduce, a diferencia del de SQS).
  case_review_queues = {
    outcomes        = "case.outcomes"
    review_requests = "case.review_requests"
    reviews         = "case.reviews"
  }

  # El nombre de la Function App forma parte de su URL y Azure recomienda <= 32 caracteres (el id
  # de host se deriva de él: dos apps con el mismo prefijo compartirían id en la misma cuenta).
  review_function_name = "func-rev-${local.caf_suffix}"
  # Storage: sin guiones y <= 24 caracteres.
  review_storage_name = replace("stfn${local.caf_suffix}", "-", "")
  # Task hub de Durable (tablas, colas y blobs con este prefijo): alfanumérico, 3-45 caracteres.
  review_task_hub = "CaseReview"
  # Una orquestación por caso pendiente: el volumen es bajo y el techo limita el gasto.
  review_max_instances = 10
  # 14 B.7: Entra ID delante de `decide`. La app pasa a anónima (sin clave) solo con la
  # autenticación de App Service activa, que es la que pone la cabecera del principal y quita la
  # del cliente: los dos van con la misma variable.
  review_entra = var.case_review_entra_client_id != ""
}

# ---------- Colas (Service Bus Basic: colas sí; topics no) ----------

resource "azurerm_servicebus_queue" "case_review" {
  # case.outcomes también con las colas del orquestador (14 A.7): es la salida del flujo asíncrono.
  for_each = merge(
    var.case_review_enabled ? local.case_review_queues : {},
    local.orchestrator_queues_on ? { outcomes = local.case_review_queues.outcomes } : {},
  )
  name                                 = each.value
  namespace_id                         = azurerm_servicebus_namespace.main.id
  max_delivery_count                   = var.max_deliveries
  lock_duration                        = "PT1M" # Arrancar una orquestación o publicar tarda ms.
  dead_lettering_on_message_expiration = true
  # Los avisos a operaciones viven 14 días, el máximo de Basic (14 A.7: con P30D, `400` en el apply).
  # Con un plazo mayor, el aviso caduca antes y pasa a la DLQ (dead_lettering_on_message_expiration).
  default_message_ttl = each.key == "review_requests" ? "P14D" : null
}

# ---------- Identidad de la app (asignada por el usuario) ----------
# Asignada por el usuario y no por el sistema: existe antes que la app, así que sus permisos están
# dados cuando el host arranca (con la del sistema, la app nace sin permisos y falla al leer su
# paquete hasta que se propagan los roles).

resource "azurerm_user_assigned_identity" "review" {
  count               = local.case_review
  name                = "id-rev-${local.caf_suffix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.ephemeral_tags
}

# ---------- Almacenamiento propio: paquete de despliegue y estado de Durable ----------
# Separado de la cuenta del carril A (stgenaipocs...): otro radio de impacto y sin claves.

resource "azurerm_storage_account" "review" {
  count                           = local.case_review
  name                            = local.review_storage_name
  resource_group_name             = azurerm_resource_group.main.name
  location                        = azurerm_resource_group.main.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  min_tls_version                 = "TLS1_2"
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = false # Solo Entra ID: ni la app ni Durable usan claves.
  tags                            = local.ephemeral_tags
}

# Con storage_account_id el contenedor se crea por Resource Manager (no por el plano de datos):
# el despliegue no necesita roles de datos sobre la cuenta.
resource "azurerm_storage_container" "review_package" {
  count                 = local.case_review
  name                  = "app-package"
  storage_account_id    = azurerm_storage_account.review[0].id
  container_access_type = "private"
}

# Roles que piden el host de Functions (AzureWebJobsStorage: blobs con propietario, por los
# bloqueos de host) y Durable sobre Azure Storage (colas de control y de trabajo, tablas de
# historial e instancias). Acotados a esta cuenta.
resource "azurerm_role_assignment" "review_storage" {
  for_each = var.case_review_enabled ? toset([
    "Storage Blob Data Owner",
    "Storage Queue Data Contributor",
    "Storage Table Data Contributor",
  ]) : toset([])
  scope                = azurerm_storage_account.review[0].id
  role_definition_name = each.value
  principal_id         = azurerm_user_assigned_identity.review[0].principal_id
}

# Service Bus: recibir solo de case.outcomes y enviar solo a sus dos colas. Sin Data Owner: el
# escalado de Functions lo usa para contar mensajes exactos; sin él, estima con peek (suficiente
# para este volumen) y la identidad no puede gestionar el namespace.
resource "azurerm_role_assignment" "review_receives_outcomes" {
  count                = local.case_review
  scope                = azurerm_servicebus_queue.case_review["outcomes"].id
  role_definition_name = "Azure Service Bus Data Receiver"
  principal_id         = azurerm_user_assigned_identity.review[0].principal_id
}

resource "azurerm_role_assignment" "review_sends" {
  for_each             = var.case_review_enabled ? toset(["review_requests", "reviews"]) : toset([])
  scope                = azurerm_servicebus_queue.case_review[each.value].id
  role_definition_name = "Azure Service Bus Data Sender"
  principal_id         = azurerm_user_assigned_identity.review[0].principal_id
}

# Telemetría sin claves (si hay observabilidad): la connection string sola no escribe.
resource "azurerm_role_assignment" "review_appi_publisher" {
  count                = var.case_review_enabled && var.observability_enabled ? 1 : 0
  scope                = azurerm_application_insights.main[0].id
  role_definition_name = "Monitoring Metrics Publisher"
  principal_id         = azurerm_user_assigned_identity.review[0].principal_id
}

# ---------- Function App en Flex Consumption ----------

resource "azurerm_service_plan" "review" {
  count               = local.case_review
  name                = "asp-rev-${local.caf_suffix}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  os_type             = "Linux"
  sku_name            = "FC1"
  tags                = local.ephemeral_tags
}

resource "azurerm_function_app_flex_consumption" "review" {
  count               = local.case_review
  name                = local.review_function_name
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  service_plan_id     = azurerm_service_plan.review[0].id

  # Paquete de despliegue en el contenedor, leído con la identidad (sin connection string).
  storage_container_type            = "blobContainer"
  storage_container_endpoint        = "${azurerm_storage_account.review[0].primary_blob_endpoint}${azurerm_storage_container.review_package[0].name}"
  storage_authentication_type       = "UserAssignedIdentity"
  storage_user_assigned_identity_id = azurerm_user_assigned_identity.review[0].id

  runtime_name           = "python"
  runtime_version        = "3.12" # azure-functions 1.x (la 2.x exige 3.13): ver la 9.P2.
  instance_memory_in_mb  = 512    # La menor: la app solo hace de relé y de reloj.
  maximum_instance_count = local.review_max_instances

  https_only                                     = true
  webdeploy_publish_basic_authentication_enabled = false # Despliegue con Entra ID, sin usuario y clave.
  # Pública: operaciones decide por HTTP con clave de función o, desde la 14 B.7, con Entra ID.
  public_network_access_enabled = true
  tags                          = local.ephemeral_tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.review[0].id]
  }

  # 14 B.7: autenticación de App Service (Easy Auth) con Entra ID. Valida el token antes de la
  # función: emisor del tenant (tokens v1) y audiencia de genaipocs-case-review; sin token, 401.
  # Los disparadores de Service Bus y Durable no pasan por aquí, solo el HTTP.
  dynamic "auth_settings_v2" {
    for_each = local.review_entra ? [1] : []
    content {
      auth_enabled           = true
      require_authentication = true
      unauthenticated_action = "Return401"
      default_provider       = "azureactivedirectory"
      require_https          = true

      active_directory_v2 {
        client_id            = var.case_review_entra_client_id
        tenant_auth_endpoint = "https://sts.windows.net/${data.azurerm_client_config.current.tenant_id}/"
        # App ID URI con el tenant (política de Entra, azure-identity/main.tf).
        allowed_audiences = ["api://${data.azurerm_client_config.current.tenant_id}/genaipocs-case-review"]
      }

      login {
        token_store_enabled = false
      }
    }
  }

  # Conexiones por identidad (<PREFIJO>__accountName / __fullyQualifiedNamespace + credential +
  # clientId). Durable no admite managedIdentityResourceId: con identidad del usuario, clientId.
  # AzureWebJobsStorage vacío a propósito (14 A.7): el proveedor 4.81 lo escribe con una cadena con
  # AccountKey aunque el Storage no admite claves, el host le da prioridad sobre __accountName y no
  # arranca (InternalServerError, ninguna función cargada).
  app_settings = merge(
    {
      AzureWebJobsStorage                 = ""
      AzureWebJobsStorage__accountName    = azurerm_storage_account.review[0].name
      AzureWebJobsStorage__credential     = "managedidentity"
      AzureWebJobsStorage__clientId       = azurerm_user_assigned_identity.review[0].client_id
      SERVICEBUS__fullyQualifiedNamespace = "${azurerm_servicebus_namespace.main.name}.servicebus.windows.net"
      SERVICEBUS__credential              = "managedidentity"
      SERVICEBUS__clientId                = azurerm_user_assigned_identity.review[0].client_id
      DURABLE_TASK_HUB                    = local.review_task_hub
      REVIEW_SLA_SECONDS                  = tostring(var.review_sla_seconds)
      REVIEW_DECIDE_AUTH                  = local.review_entra ? "entra" : "key"
    },
    var.observability_enabled ? {
      APPLICATIONINSIGHTS_AUTHENTICATION_STRING = "ClientId=${azurerm_user_assigned_identity.review[0].client_id};Authorization=AAD"
    } : {},
  )

  site_config {
    minimum_tls_version                    = "1.3" # S.6: el máximo que admite el proveedor
    application_insights_connection_string = var.observability_enabled ? azurerm_application_insights.main[0].connection_string : null
  }

  # Sin los roles, el host arranca y no puede leer el paquete ni el task hub.
  depends_on = [
    azurerm_role_assignment.review_storage,
    azurerm_role_assignment.review_receives_outcomes,
    azurerm_role_assignment.review_sends,
  ]

  lifecycle {
    # Sin ignore_changes de AzureWebJobsStorage (14 A.9): la API descarta el ajuste vacío y el
    # `plan` propone volver a ponerlo siempre, pero ese cambio es la cura. En cada actualización
    # en sitio, el proveedor 4.81 escribe la cadena con AccountKey si Terraform no envía el vacío;
    # con ignore_changes (14 A.8) no lo enviaba y el host dejó de arrancar (403 del Storage).

    precondition {
      condition     = length(local.review_function_name) <= 32
      error_message = "El nombre de la Function App pasa de 32 caracteres: acorta project/environment."
    }
  }
}
