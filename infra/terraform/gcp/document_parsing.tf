# Pasada 3.P3, parsing gestionado en GCP: procesador Layout Parser de Document AI para el parser del
# indexer (DOCUMENTS__PARSER=gcp). Desactivado por defecto (document_parsing_enabled = false).
# Sin coste fijo: ~10 $ por 1.000 páginas (layout parser, online hasta 15 páginas).
#
# Multirregión `eu` (endpoint eu-documentai.googleapis.com), no europe-west4: Document AI solo
# tiene `us` y `eu`. La versión del procesador no se fija aquí: la elige el adaptador con
# DOCUMENTS__GCP_PROCESSOR_VERSION (vacío = la versión por defecto, la v1.0 estable en `eu`).

locals {
  document_parsing = var.document_parsing_enabled ? 1 : 0
}

resource "google_document_ai_processor" "layout" {
  count        = local.document_parsing
  location     = "eu"
  display_name = "${local.name}-layout"
  type         = "LAYOUT_PARSER_PROCESSOR"

  depends_on = [google_project_service.enabled]
}

# `process_document` sobre el procesador (sin coste: el rol solo da permiso).
resource "google_project_iam_member" "app_document_ai" {
  project = var.project_id
  role    = "roles/documentai.apiUser"
  member  = google_service_account.app.member
}
