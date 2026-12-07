# Pasada 3.P5: plan simulado (sin credenciales, sin red, sin coste) del aviso "documento
# publicado": contenedor documents -> Event Grid (CloudEvents) -> cola del indexer.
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

  mock_resource "azurerm_storage_account" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-test/providers/Microsoft.Storage/storageAccounts/sttest"
    }
  }

  mock_resource "azurerm_servicebus_queue" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-test/providers/Microsoft.ServiceBus/namespaces/sb-test/queues/knowledge.documents"
    }
  }

  mock_resource "azurerm_eventgrid_system_topic" {
    override_during = plan
    defaults = {
      # Bloque de configuración: el mock completa cada elemento con un objeto, no con una lista.
      identity = { principal_id = "00000000-0000-0000-0000-000000000004", tenant_id = "00000000-0000-0000-0000-000000000001" }
    }
  }
}

mock_provider "azapi" {}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000003"
  budget_email    = "alertas@genaipocs.example"
}

run "document_events_disabled_by_default" {
  command = plan

  assert {
    condition     = length(azurerm_eventgrid_system_topic.documents) == 0 && length(azurerm_storage_container.documents) == 0 && output.document_events == null
    error_message = "Sin document_events_enabled no hay contenedor, system topic ni output."
  }
}

run "blob_events_reach_the_indexer_queue_as_cloudevents_without_keys" {
  command = plan

  variables {
    document_events_enabled = true
  }

  assert {
    condition = (
      azurerm_eventgrid_system_topic.documents[0].topic_type == "Microsoft.Storage.StorageAccounts"
      && azurerm_eventgrid_system_topic.documents[0].source_resource_id == azurerm_storage_account.docs.id
    )
    error_message = "System topic de la cuenta de almacenamiento del carril A."
  }

  assert {
    condition = (
      azurerm_eventgrid_system_topic_event_subscription.document_published[0].service_bus_queue_endpoint_id == azurerm_servicebus_queue.knowledge.id
      && azurerm_eventgrid_system_topic_event_subscription.document_published[0].event_delivery_schema == "CloudEventSchemaV1_0"
      && toset(azurerm_eventgrid_system_topic_event_subscription.document_published[0].included_event_types) == toset(["Microsoft.Storage.BlobCreated", "Microsoft.Storage.BlobDeleted"])
    )
    error_message = "Altas y borrados, en CloudEvents, a la cola del indexer."
  }

  assert {
    condition     = azurerm_eventgrid_system_topic_event_subscription.document_published[0].subject_filter[0].subject_begins_with == "/blobServices/default/containers/documents/"
    error_message = "Solo avisa el contenedor documents (no el del carril A)."
  }

  assert {
    condition = (
      azurerm_eventgrid_system_topic_event_subscription.document_published[0].delivery_identity[0].type == "SystemAssigned"
      && azurerm_role_assignment.event_grid_sends_to_indexer[0].role_definition_name == "Azure Service Bus Data Sender"
      && azurerm_role_assignment.event_grid_sends_to_indexer[0].principal_id == "00000000-0000-0000-0000-000000000004"
      && azurerm_role_assignment.event_grid_sends_to_indexer[0].scope == azurerm_servicebus_queue.knowledge.id
    )
    error_message = "Entrega con la identidad del system topic y rol de envío solo sobre la cola (Service Bus sin SAS)."
  }

  assert {
    condition     = output.document_events.container == "documents"
    error_message = "El output da DOCUMENTS__BLOB_CONTAINER."
  }
}
