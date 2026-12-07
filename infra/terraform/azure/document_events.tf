# Pasada 3.P5, "documento publicado" en Azure: el partner sube o borra un blob en el contenedor
# `documents`, Event Grid avisa (CloudEvents 1.0) y lo entrega en la cola del indexer
# (knowledge.documents), que lo traduce a un `sync` (services/indexer/src/indexer/events.py).
# Desactivado por defecto (document_events_enabled = false). Coste ~0 $: Event Grid cobra
# 0,60 $ por millón de operaciones (las primeras 100.000 al mes, gratis).
#
# Contenedor en la cuenta del carril A (`docs`, que ya existe) y no una cuenta nueva: un system
# topic es uno por cuenta de almacenamiento, y el filtro por asunto separa los contenedores.
# Sin claves en ningún salto: Service Bus tiene la autenticación local desactivada, así que
# Event Grid entrega con la identidad gestionada del system topic (Azure Service Bus Data Sender).

locals {
  document_events = var.document_events_enabled ? 1 : 0
}

resource "azurerm_storage_container" "documents" {
  count                 = local.document_events
  name                  = "documents"
  storage_account_id    = azurerm_storage_account.docs.id
  container_access_type = "private"
}

resource "azurerm_eventgrid_system_topic" "documents" {
  count               = local.document_events
  name                = "evgt-${local.caf_suffix}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location # La del origen (la cuenta).
  source_resource_id  = azurerm_storage_account.docs.id
  topic_type          = "Microsoft.Storage.StorageAccounts"
  tags                = local.tags

  identity {
    type = "SystemAssigned"
  }
}

resource "azurerm_role_assignment" "event_grid_sends_to_indexer" {
  count                = local.document_events
  scope                = azurerm_servicebus_queue.knowledge.id
  role_definition_name = "Azure Service Bus Data Sender"
  principal_id         = azurerm_eventgrid_system_topic.documents[0].identity[0].principal_id
}

resource "azurerm_eventgrid_system_topic_event_subscription" "document_published" {
  count                         = local.document_events
  name                          = "document-published"
  system_topic                  = azurerm_eventgrid_system_topic.documents[0].name
  resource_group_name           = azurerm_resource_group.main.name
  service_bus_queue_endpoint_id = azurerm_servicebus_queue.knowledge.id
  event_delivery_schema         = "CloudEventSchemaV1_0"
  included_event_types          = ["Microsoft.Storage.BlobCreated", "Microsoft.Storage.BlobDeleted"]

  # Solo el contenedor de documentos (el del carril A, knowledge-docs, no avisa).
  subject_filter {
    subject_begins_with = "/blobServices/default/containers/documents/"
  }

  delivery_identity {
    type = "SystemAssigned"
  }

  # Si la cola no acepta (rol aún propagándose, cuota), Event Grid reintenta durante 24 h.
  retry_policy {
    max_delivery_attempts = 30
    event_time_to_live    = 1440
  }

  depends_on = [azurerm_role_assignment.event_grid_sends_to_indexer]
}
