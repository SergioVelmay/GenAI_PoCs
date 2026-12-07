# Pasada 3.P7: plan simulado (sin credenciales, sin red, sin coste) del log tipo Kafka en GCP:
# Managed Kafka mínimo, privado en la subred, temas del indexer y rol de cliente para la app.
#
#   terraform test   (en infra/terraform/gcp; lo ejecuta la CI)

mock_provider "google" {
  mock_data "google_project" {
    defaults = {
      number = "123456789012"
    }
  }

  # El provider valida el formato de los miembros de IAM: los valores aleatorios no pasan.
  mock_resource "google_service_account" {
    defaults = {
      email  = "genaipocs-dev-test@genaipocs-test.iam.gserviceaccount.com"
      member = "serviceAccount:genaipocs-dev-test@genaipocs-test.iam.gserviceaccount.com"
      name   = "projects/genaipocs-test/serviceAccounts/genaipocs-dev-test@genaipocs-test.iam.gserviceaccount.com"
    }
  }
}

mock_provider "google-beta" {}

variables {
  project_id      = "genaipocs-test"
  billing_account = "000000-000000-000000"
  budget_email    = "alertas@genaipocs.example"
}

run "event_log_disabled_by_default" {
  command = plan

  assert {
    condition     = length(google_managed_kafka_cluster.log) == 0 && length(google_managed_kafka_topic.log) == 0 && output.event_log == null
    error_message = "Sin event_log_enabled no hay clúster (coste por horas), temas ni output."
  }

  assert {
    condition     = contains(var.services, "managedkafka.googleapis.com")
    error_message = "La API se habilita siempre (sin coste); el clúster, no."
  }
}

run "smallest_private_cluster_with_the_indexer_topics" {
  command = plan

  variables {
    event_log_enabled = true
  }

  assert {
    condition = (
      tostring(google_managed_kafka_cluster.log[0].capacity_config[0].vcpu_count) == "3"
      && tostring(google_managed_kafka_cluster.log[0].capacity_config[0].memory_bytes) == "3221225472"
    )
    error_message = "El tamaño mínimo (3 vCPU, 3 GiB): cobra por horas aunque no haya tráfico."
  }

  assert {
    condition     = google_managed_kafka_cluster.log[0].gcp_config[0].access_config[0].network_configs[0].subnet == "projects/genaipocs-test/regions/europe-west4/subnetworks/default"
    error_message = "Privado en la subred default de la región (configurable con event_log_subnet)."
  }

  assert {
    condition = (
      google_managed_kafka_topic.log["knowledge.documents"].partition_count == 2
      && google_managed_kafka_topic.log["knowledge.documents.dlq"].partition_count == 1
      && google_managed_kafka_topic.log["knowledge.documents"].configs["retention.ms"] == "604800000"
    )
    error_message = "Los temas del emulador: trabajo con 2 particiones, DLQ con 1 y 7 días para releer."
  }

  assert {
    condition     = google_project_iam_member.app_managed_kafka[0].role == "roles/managedkafka.client"
    error_message = "La app se conecta con su identidad (OAUTHBEARER), sin claves."
  }
}
