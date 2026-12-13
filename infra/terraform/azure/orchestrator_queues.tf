# 14 A.7: colas del flujo asíncrono del orquestador (fase 9) en Service Bus, sin los workers.
#
# Hasta la 14 A.7 solo existían support.emails (con los workers de Container Apps, 10.6) y
# case.outcomes (con la revisión, 9.P2): el triaje publica en case.triaged.<especialista> y Service
# Bus no crea colas al publicar, así que el flujo asíncrono no podía correr en Azure. Con
# orchestrator_queues_enabled están todas (support.emails y case.outcomes, en sus ficheros, con la
# misma condición) y los workers se pueden ejecutar desde el portátil con Entra ID.
#
# Basic: colas sí; la detección de duplicados del broker exige Standard (~10 €/mes de base), así
# que la deduplicación sigue siendo la del CaseStore. Coste: por operación (~0 en reposo).

locals {
  orchestrator_queues_on = var.orchestrator_queues_enabled || var.queue_workers_enabled

  # Nombres = temas del dominio (orchestrator.async_flow.triaged_topic): el adaptador no los traduce.
  orchestrator_triaged_queues = local.orchestrator_queues_on ? {
    refunds   = "case.triaged.refunds"
    creative  = "case.triaged.creative"
    knowledge = "case.triaged.knowledge"
  } : {}
}

resource "azurerm_servicebus_queue" "case_triaged" {
  for_each                             = local.orchestrator_triaged_queues
  name                                 = each.value
  namespace_id                         = azurerm_servicebus_namespace.main.id
  max_delivery_count                   = var.max_deliveries
  lock_duration                        = "PT5M" # Un especialista con LLM tarda segundos o minutos.
  dead_lettering_on_message_expiration = true
}
