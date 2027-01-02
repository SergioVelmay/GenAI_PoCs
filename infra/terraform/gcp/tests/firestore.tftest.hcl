# Fase 15.3: plan simulado (sin credenciales, sin red, sin coste) de Firestore como base
# vectorial: apagado por defecto, base (default) en la región, un índice vectorial con las
# dimensiones del indexer y solo lectura/escritura de documentos para la aplicación.
#
#   terraform test   (en infra/terraform/gcp; lo ejecuta la CI)

mock_provider "google" {
  mock_data "google_project" {
    defaults = {
      number = "123456789012"
    }
  }

  mock_resource "google_service_account" {
    defaults = {
      email  = "genaipocs-dev-test@genaipocs-test.iam.gserviceaccount.com"
      member = "serviceAccount:genaipocs-dev-test@genaipocs-test.iam.gserviceaccount.com"
      name   = "projects/genaipocs-test/serviceAccounts/genaipocs-dev-test@genaipocs-test.iam.gserviceaccount.com"
      id     = "projects/genaipocs-test/serviceAccounts/genaipocs-dev-test@genaipocs-test.iam.gserviceaccount.com"
    }
  }
}

mock_provider "google-beta" {}

variables {
  project_id      = "genaipocs-test"
  billing_account = "000000-000000-000000"
  budget_email    = "alertas@genaipocs.example"
}

run "off_by_default" {
  command = plan

  variables {
    # Los servicios de la 15.4 exigen Firestore y el tfvars local puede tenerlos activos.
    retrieval_enabled = false
    edge_enabled      = false
    firestore_enabled = false
  }

  assert {
    condition     = length(google_firestore_database.default) == 0 && length(google_firestore_index.knowledge_vectors) == 0
    error_message = "Firestore debe estar apagado por defecto (la CI no crea nada)."
  }

  assert {
    condition     = contains(var.services, "firestore.googleapis.com")
    error_message = "La API de Firestore se habilita siempre: es gratis y la base depende de ella."
  }
}

run "default_database_in_the_region" {
  command = plan

  variables {
    firestore_enabled = true
  }

  assert {
    condition     = google_firestore_database.default[0].name == "(default)" && google_firestore_database.default[0].location_id == "europe-west4"
    error_message = "Solo la base (default) tiene capa gratuita, y va en la región del proyecto."
  }

  assert {
    condition     = google_firestore_database.default[0].database_edition == "STANDARD" && google_firestore_database.default[0].type == "FIRESTORE_NATIVE"
    error_message = "Edición Standard en modo nativo: la de la capa gratuita y la de findNearest."
  }
}

run "one_vector_index_with_the_facets" {
  command = plan

  variables {
    firestore_enabled = true
  }

  assert {
    condition     = google_firestore_index.knowledge_vectors[0].fields[0].field_path == "facets" && google_firestore_index.knowledge_vectors[0].fields[0].array_config == "CONTAINS"
    error_message = "El primer campo del índice es facets con array-contains (adaptador gcp_firestore)."
  }

  assert {
    condition     = google_firestore_index.knowledge_vectors[0].fields[2].vector_config[0].dimension == 1024
    error_message = "El vector tiene las 1024 dimensiones del indexer."
  }

  assert {
    condition     = google_firestore_index.knowledge_vectors[0].collection == "knowledge"
    error_message = "La colección coincide con GCP_FIRESTORE__COLLECTION."
  }
}

run "app_reads_and_writes_documents_only" {
  command = plan

  variables {
    firestore_enabled = true
  }

  assert {
    condition     = google_project_iam_member.app_firestore[0].role == "roles/datastore.user"
    error_message = "La aplicación solo lee y escribe documentos: sin datastore.owner ni admin."
  }
}
