# Pasada 3.P7, log tipo Kafka en GCP: Managed Service for Apache Kafka para el broker `kafka` del
# indexer (INDEXER__BROKER=kafka). Desactivado por defecto (event_log_enabled = false). **Coste
# por horas aunque no haya tráfico**: mínimo 3 vCPU y 3 GiB (del orden de 0,3 $/h, ~200 $/mes)
# más el almacenamiento: solo efímero (apply → probar → destroy).
#
# - Privado: los brokers tienen IP en la subred indicada (por defecto, la `default` de la región);
#   se llega desde Cloud Run/GKE en esa VPC (fase 15) o un bastión, no desde el portátil.
# - Temas con `google_managed_kafka_topic` (aquí sí hay API, a diferencia de MSK Serverless).
# - Sin claves: OAUTHBEARER con el token de Google (adapters/kafka_auth.py) y
#   `roles/managedkafka.client` para la cuenta de servicio de la aplicación.

locals {
  event_log = var.event_log_enabled ? 1 : 0
  # Los mismos temas que el emulador de Event Hubs (infra/local/eventhubs/config.json).
  event_log_topics = {
    "knowledge.documents"     = 2
    "knowledge.documents.dlq" = 1
  }
  event_log_subnet = coalesce(
    var.event_log_subnet,
    "projects/${var.project_id}/regions/${var.region}/subnetworks/default",
  )
}

resource "google_managed_kafka_cluster" "log" {
  count      = local.event_log
  cluster_id = "${local.name}-log"
  location   = var.region
  labels     = local.ephemeral_labels

  capacity_config {
    vcpu_count   = 3          # El mínimo del servicio.
    memory_bytes = 3221225472 # 3 GiB: 1 GiB por vCPU, también el mínimo.
  }

  gcp_config {
    access_config {
      network_configs {
        subnet = local.event_log_subnet
      }
    }
  }

  depends_on = [google_project_service.enabled]
}

resource "google_managed_kafka_topic" "log" {
  for_each           = var.event_log_enabled ? local.event_log_topics : {}
  topic_id           = each.key
  cluster            = google_managed_kafka_cluster.log[0].cluster_id
  location           = var.region
  partition_count    = each.value
  replication_factor = 3
  configs = {
    "retention.ms" = "604800000" # 7 días para releer (indexer.replay), como en Event Hubs.
  }
}

resource "google_project_iam_member" "app_managed_kafka" {
  count   = local.event_log
  project = var.project_id
  role    = "roles/managedkafka.client"
  member  = google_service_account.app.member
}
