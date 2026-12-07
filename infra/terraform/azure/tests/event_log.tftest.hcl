# Pasada 3.P7: plan simulado (sin credenciales, sin red, sin coste) del log tipo Kafka en Azure:
# Event Hubs Standard sin SAS, los temas del indexer y los roles de datos.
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

  mock_resource "azurerm_eventhub_namespace" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-test/providers/Microsoft.EventHub/namespaces/evhns-test"
    }
  }
}

mock_provider "azapi" {}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000003"
  budget_email    = "alertas@genaipocs.example"
}

run "event_log_disabled_by_default" {
  command = plan

  assert {
    condition     = length(azurerm_eventhub_namespace.log) == 0 && length(azurerm_eventhub.log) == 0 && output.event_log == null
    error_message = "Sin event_log_enabled no hay namespace (~22 $/mes), temas ni output."
  }
}

run "standard_namespace_without_sas_and_the_indexer_topics" {
  command = plan

  variables {
    event_log_enabled = true
  }

  assert {
    condition = (
      azurerm_eventhub_namespace.log[0].sku == "Standard"
      && azurerm_eventhub_namespace.log[0].local_authentication_enabled == false
      && azurerm_eventhub_namespace.log[0].auto_inflate_enabled == false
    )
    error_message = "Standard (Basic no tiene Kafka), sin SAS y sin autoinflado."
  }

  assert {
    condition = (
      azurerm_eventhub.log["knowledge.documents"].partition_count == 2
      && azurerm_eventhub.log["knowledge.documents.dlq"].partition_count == 1
      && azurerm_eventhub.log["knowledge.documents"].message_retention == 7
    )
    error_message = "Los temas del emulador: trabajo con 2 particiones y DLQ con 1; 7 días para releer."
  }

  assert {
    condition     = toset(keys(azurerm_role_assignment.me_event_log)) == toset(["Azure Event Hubs Data Sender", "Azure Event Hubs Data Receiver"])
    error_message = "Quien despliega publica y consume con Entra ID (roles de datos, no Owner)."
  }

  assert {
    condition     = output.event_log.bootstrap_servers == "evhns-genaipocs-dev-swc-001.servicebus.windows.net:9093"
    error_message = "El output es el valor de KAFKA__BOOTSTRAP_SERVERS (namespace en el 9093)."
  }
}
