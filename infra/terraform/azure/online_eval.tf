# Pasada 12.P5: evaluación continua del booking agent en Foundry. La evaluación y la regla no son
# recursos de ARM (plano de datos del proyecto): las crea scripts/provision_foundry_online_eval.py
# desde evals/online/booking-agent.yaml, la misma especificación que el online_eval.tf de AWS y de
# GCP. Aquí solo va el permiso: la regla se ejecuta con la identidad del proyecto, que necesita
# *Foundry User* sobre la cuenta (guía de evaluación continua de Foundry).
#
# Sin coste fijo: se paga el juez por evaluación (tope por hora de la especificación). A diferencia
# de AWS y GCP, el servicio juzga las respuestas que guarda el propio Agent Service: no depende del
# contenido en las trazas (el canal de evaluación de la 12.P6 no hace falta aquí).

resource "azurerm_role_assignment" "foundry_project_online_eval" {
  # Solo variables en la condición (como foundry_project_memory_models): los ids del proyecto se
  # conocen tras el apply.
  count                = var.online_eval_enabled && var.foundry_enabled ? 1 : 0
  scope                = azurerm_cognitive_account.foundry[0].id
  role_definition_name = "Foundry User"
  principal_id         = local.foundry_project_principal_id
}
