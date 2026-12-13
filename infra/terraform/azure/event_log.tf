# Pasada 3.P7, log tipo Kafka en Azure: namespace de Event Hubs Standard (endpoint Kafka en 9093)
# para el broker `kafka` del indexer (INDEXER__BROKER=kafka). Desactivado por defecto
# (event_log_enabled = false). Coste: ~0,03 $/h por unidad de procesamiento (~22 $/mes con 1)
# más 0,028 $ por millón de eventos: efímero mientras no haga falta.
#
# - Basic no tiene endpoint Kafka: Standard es el mínimo.
# - Cada event hub es un tema Kafka; los grupos de consumidores Kafka no se declaran (los crea el
#   cliente al hacer commit), a diferencia de los de Event Hubs (AMQP).
# - Sin claves: SAS desactivado y token de Entra ID por OAUTHBEARER (adapters/kafka_auth.py), con
#   los roles de datos Sender y Receiver para quien despliega (el indexer los recibirá en su
#   identidad gestionada en la fase 14).

locals {
  event_log = var.event_log_enabled ? 1 : 0
  # Los mismos temas que el emulador (infra/local/eventhubs/config.json), sin los de los tests.
  event_log_topics = {
    "knowledge.documents"     = 2
    "knowledge.documents.dlq" = 1
  }
}

resource "azurerm_eventhub_namespace" "log" {
  count                        = local.event_log
  name                         = "evhns-${local.caf_suffix}"
  resource_group_name          = azurerm_resource_group.main.name
  location                     = azurerm_resource_group.main.location
  sku                          = "Standard"
  capacity                     = 1
  auto_inflate_enabled         = false # Sin crecer solo: el coste no sube sin que se decida.
  local_authentication_enabled = false # Nada de SAS: solo Entra ID.
  minimum_tls_version          = "1.2"
  tags                         = local.ephemeral_tags
}

resource "azurerm_eventhub" "log" {
  for_each          = var.event_log_enabled ? local.event_log_topics : {}
  name              = each.key
  namespace_id      = azurerm_eventhub_namespace.log[0].id
  partition_count   = each.value
  message_retention = 7 # Días: lo que se puede releer (indexer.replay). Máximo en Standard.
}

resource "azurerm_role_assignment" "me_event_log" {
  for_each             = toset(var.event_log_enabled ? ["Azure Event Hubs Data Sender", "Azure Event Hubs Data Receiver"] : [])
  scope                = azurerm_eventhub_namespace.log[0].id
  role_definition_name = each.key
  principal_id         = data.azurerm_client_config.current.object_id
}
