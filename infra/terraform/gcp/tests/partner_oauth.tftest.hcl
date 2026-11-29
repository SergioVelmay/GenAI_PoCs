# Pasada 6.P3: plan simulado del OAuth saliente con Agent Identity (sin credenciales ni coste).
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
    }
  }

  mock_resource "google_agent_identity_auth_provider" {
    defaults = {
      name = "projects/genaipocs-test/locations/europe-west1/authProviders/genaipocs-partner"
    }
  }
}

mock_provider "google-beta" {}

variables {
  project_id            = "genaipocs-test"
  billing_account       = "000000-000000-000000"
  budget_email          = "alertas@genaipocs.example"
  agent_gateway_enabled = true
  partner_enabled       = true
  partner_client_id     = "genaipocs"
  partner_client_secret = "solo-para-el-plan-simulado"
}

run "partner_needs_the_gateway" {
  command = plan

  variables {
    agent_gateway_enabled = false
  }

  assert {
    condition     = length(google_agent_identity_auth_provider.partner) == 0
    error_message = "Sin Agent Gateway no hay salida gobernada: no se crea el auth provider."
  }
}

run "three_legged_oauth_with_pkce" {
  command = plan

  assert {
    condition     = google_agent_identity_auth_provider.partner[0].auth_provider_type_params[0].three_legged_oauth[0].enable_pkce
    error_message = "3LO con PKCE."
  }

  assert {
    condition     = length(google_agent_identity_auth_provider.partner[0].allowed_scopes) == 1 && contains(google_agent_identity_auth_provider.partner[0].allowed_scopes, "points:read")
    error_message = "Solo el scope de la API del partner."
  }

  assert {
    condition     = google_agent_registry_service.partner[0].interfaces[0].protocol_binding == "HTTP_JSON" && google_agent_registry_service.partner[0].endpoint_spec[0].type == "NO_SPEC"
    error_message = "La API del partner se registra como endpoint HTTP, no como servidor MCP."
  }

  assert {
    condition     = length(google_agent_registry_binding.partner) == 0
    error_message = "Sin las URN del registro (tras desplegar), no hay binding."
  }
}

run "binding_once_the_urns_exist" {
  command = apply # con mocks: hace falta para leer el nombre calculado del auth provider

  variables {
    partner_agent_urn    = "urn:agent:genaipocs:dev:booking"
    partner_endpoint_urn = "urn:endpoint:genaipocs:dev:partner"
  }

  assert {
    condition     = google_agent_registry_binding.partner[0].auth_provider_binding[0].auth_provider == "projects/genaipocs-test/locations/europe-west1/authProviders/genaipocs-partner"
    error_message = "El binding usa el auth provider del partner."
  }
}
