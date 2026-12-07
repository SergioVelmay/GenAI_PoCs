# Pasada 3.P5: plan simulado (sin credenciales, sin red, sin coste) del aviso "documento
# publicado": bucket -> notificación de Cloud Storage (JSON_API_V1) -> tema del indexer.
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

  mock_data "google_storage_project_service_account" {
    defaults = {
      email_address = "service-123456789012@gs-project-accounts.iam.gserviceaccount.com"
      member        = "serviceAccount:service-123456789012@gs-project-accounts.iam.gserviceaccount.com"
    }
  }

  mock_resource "google_pubsub_topic" {
    override_during = plan
    defaults = {
      id = "projects/genaipocs-test/topics/knowledge.documents"
    }
  }
}

mock_provider "google-beta" {}

variables {
  project_id      = "genaipocs-test"
  billing_account = "000000-000000-000000"
  budget_email    = "alertas@genaipocs.example"
}

run "document_events_disabled_by_default" {
  command = plan

  assert {
    condition     = length(google_storage_bucket.documents) == 0 && length(google_storage_notification.documents) == 0 && output.document_events == null
    error_message = "Sin document_events_enabled no hay bucket, notificación ni output."
  }
}

run "bucket_notifies_the_indexer_topic_with_the_object_resource" {
  command = plan

  variables {
    document_events_enabled = true
  }

  assert {
    condition = (
      google_storage_notification.documents[0].topic == "projects/genaipocs-test/topics/knowledge.documents"
      && google_storage_notification.documents[0].payload_format == "JSON_API_V1"
      && toset(google_storage_notification.documents[0].event_types) == toset(["OBJECT_FINALIZE", "OBJECT_DELETE", "OBJECT_METADATA_UPDATE"])
    )
    error_message = "Altas, borrados y cambios de metadatos, con el recurso del objeto (bucket + name), al tema del indexer."
  }

  assert {
    condition = (
      google_pubsub_topic_iam_member.gcs_publishes_documents[0].role == "roles/pubsub.publisher"
      && google_pubsub_topic_iam_member.gcs_publishes_documents[0].member == "serviceAccount:service-123456789012@gs-project-accounts.iam.gserviceaccount.com"
    )
    error_message = "Publica el agente de servicio de Cloud Storage (sin él, la notificación no se crea)."
  }

  assert {
    condition = (
      google_storage_bucket.documents[0].public_access_prevention == "enforced"
      && google_storage_bucket.documents[0].force_destroy == false
      && google_storage_bucket_iam_member.app_reads_documents[0].role == "roles/storage.objectViewer"
    )
    error_message = "Bucket privado con los originales del partner (no se borra con datos); la app solo lee."
  }

  assert {
    condition     = output.document_events == "genaipocs-test-documents"
    error_message = "El output es el valor de DOCUMENTS__GCS_BUCKET."
  }
}
