# Pasada 3.P3, parsing gestionado en Azure: cuenta de Document Intelligence (kind FormRecognizer)
# para el parser `prebuilt-layout` del indexer (DOCUMENTS__PARSER=azure). Desactivado por defecto
# (document_parsing_enabled = false). F0: 500 páginas al mes gratis, pero solo analiza las dos
# primeras páginas de cada documento; S0: ~10 $ por 1.000 páginas (layout), sin coste fijo.
#
# Cuenta propia y no la de Foundry (AIServices): el F0 de Document Intelligence solo existe en la
# cuenta FormRecognizer, y así el parsing se enciende sin depender de foundry_enabled. Sin claves:
# autenticación local desactivada y rol "Cognitive Services User" para quien despliega (el indexer
# en Container Apps lo recibirá en su identidad gestionada en la fase 14).

locals {
  document_parsing = var.document_parsing_enabled ? 1 : 0
}

resource "azurerm_cognitive_account" "document_intelligence" {
  count                 = local.document_parsing
  name                  = "di-${local.caf_suffix}"
  resource_group_name   = azurerm_resource_group.main.name
  location              = azurerm_resource_group.main.location
  kind                  = "FormRecognizer"
  sku_name              = var.document_intelligence_sku
  custom_subdomain_name = "di-${local.caf_suffix}" # Exigido por Entra ID.
  local_auth_enabled    = false
  tags                  = local.tags
}

resource "azurerm_role_assignment" "me_document_intelligence" {
  count                = local.document_parsing
  scope                = azurerm_cognitive_account.document_intelligence[0].id
  role_definition_name = "Cognitive Services User"
  principal_id         = data.azurerm_client_config.current.object_id
}
