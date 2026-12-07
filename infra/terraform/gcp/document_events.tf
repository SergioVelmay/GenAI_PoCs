# Pasada 3.P5, "documento publicado" en GCP: el partner sube, cambia o borra un objeto en el bucket
# de documentos y Cloud Storage publica una notificación (JSON_API_V1) en el tema del indexer
# (knowledge.documents), que la traduce a un `sync` (services/indexer/src/indexer/events.py).
# Desactivado por defecto (document_events_enabled = false). Coste ~0 $: las notificaciones son
# gratis y Pub/Sub cobra por volumen (10 GiB al mes gratis); se paga el almacenamiento del bucket.
#
# Notificación de Cloud Storage → Pub/Sub, no Eventarc (cambio del plan, 3.P): Eventarc entrega por
# push a un servicio HTTP y el worker consume por pull, como en SQS y Service Bus.

locals {
  document_events = var.document_events_enabled ? 1 : 0
}

resource "google_storage_bucket" "documents" {
  count    = local.document_events
  name     = "${var.project_id}-documents"
  location = var.region
  labels   = local.labels

  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  # Son los originales del partner (no una copia regenerable): apagarlo exige vaciarlo antes.
  force_destroy = false

  depends_on = [google_project_service.enabled]
}

# Agente de servicio de Cloud Storage: es quien publica las notificaciones en el tema.
data "google_storage_project_service_account" "gcs" {
  count = local.document_events
}

resource "google_pubsub_topic_iam_member" "gcs_publishes_documents" {
  count  = local.document_events
  topic  = google_pubsub_topic.knowledge.id
  role   = "roles/pubsub.publisher"
  member = data.google_storage_project_service_account.gcs[0].member
}

resource "google_storage_notification" "documents" {
  count          = local.document_events
  bucket         = google_storage_bucket.documents[0].name
  topic          = google_pubsub_topic.knowledge.id
  payload_format = "JSON_API_V1" # El recurso del objeto en el cuerpo (bucket + name).
  # METADATA_UPDATE: cambiar la ACL o el idioma de un documento también lo reindexa.
  event_types = ["OBJECT_FINALIZE", "OBJECT_DELETE", "OBJECT_METADATA_UPDATE"]

  depends_on = [google_pubsub_topic_iam_member.gcs_publishes_documents]
}

# El worker (genaipocs-dev-app) descarga lo que avisa la notificación (claim-check).
resource "google_storage_bucket_iam_member" "app_reads_documents" {
  count  = local.document_events
  bucket = google_storage_bucket.documents[0].name
  role   = "roles/storage.objectViewer"
  member = google_service_account.app.member
}
