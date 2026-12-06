# Pasada 8.P3, PII gestionado en Azure: cuenta de Azure Language (kind TextAnalytics) para el
# detector de PII del harness (GUARDRAILS__PII=azure). Desactivado por defecto
# (language_enabled = false). F0: 5.000 registros de texto al mes gratis (un registro = 1.000
# caracteres; al agotarlos, 429 y el harness redacta con patrones). Solo un F0 por suscripción.
#
# Cuenta propia y no la de Foundry (AIServices): la PII de texto desde AIServices no está
# documentada (decisión del 05-12-2026). Sin claves: autenticación local desactivada y rol
# "Cognitive Services Language Reader" (incluye Language/analyze-text/action) para quien despliega.
#
# Requisito humano: la primera cuenta TextAnalytics de una suscripción exige aceptar los términos
# de IA responsable en el portal (ARM no tiene ese campo; sin aceptarlos, el apply falla con
# ResourceKindRequireAcceptTerms). Ver docs/pendientes-cloud.md#fase-8-paridad.

locals {
  language = var.language_enabled ? 1 : 0
}

resource "azurerm_cognitive_account" "language" {
  count                 = local.language
  name                  = "lang-${local.caf_suffix}"
  resource_group_name   = azurerm_resource_group.main.name
  location              = azurerm_resource_group.main.location
  kind                  = "TextAnalytics"
  sku_name              = var.language_sku
  custom_subdomain_name = "lang-${local.caf_suffix}" # Exigido por Entra ID.
  local_auth_enabled    = false
  tags                  = local.tags
}

resource "azurerm_role_assignment" "me_language" {
  count                = local.language
  scope                = azurerm_cognitive_account.language[0].id
  role_definition_name = "Cognitive Services Language Reader"
  principal_id         = data.azurerm_client_config.current.object_id
}
