# Pasada 3.P3: plan simulado (sin credenciales, sin red, sin coste) del procesador Layout Parser de
# Document AI del indexer. `terraform validate` no evalúa los recursos con count = 0.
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

  mock_resource "google_document_ai_processor" {
    override_during = plan
    defaults = {
      id = "projects/genaipocs-test/locations/eu/processors/0123456789abcdef"
    }
  }
}

mock_provider "google-beta" {}

variables {
  project_id      = "genaipocs-test"
  billing_account = "000000-000000-000000"
  budget_email    = "alertas@genaipocs.example"
}

run "document_parsing_disabled_by_default" {
  command = plan

  assert {
    condition     = length(google_document_ai_processor.layout) == 0 && output.document_ai_processor == null
    error_message = "Sin document_parsing_enabled no hay procesador ni output."
  }

  assert {
    condition     = google_project_iam_member.app_document_ai.role == "roles/documentai.apiUser" && contains(var.services, "documentai.googleapis.com")
    error_message = "El rol de la aplicación y la API no tienen coste: siempre."
  }
}

run "layout_parser_in_the_eu_multiregion" {
  command = plan

  variables {
    document_parsing_enabled = true
  }

  assert {
    condition = (
      google_document_ai_processor.layout[0].type == "LAYOUT_PARSER_PROCESSOR"
      && google_document_ai_processor.layout[0].location == "eu"
    )
    error_message = "Layout Parser en la multirregión eu (el adaptador usa eu-documentai.googleapis.com)."
  }

  assert {
    condition     = output.document_ai_processor == "projects/genaipocs-test/locations/eu/processors/0123456789abcdef"
    error_message = "El output es el valor de DOCUMENTS__GCP_PROCESSOR (projects/<p>/locations/eu/processors/<id>)."
  }
}
