# Fase 15.6: plan simulado (sin credenciales, sin red, sin coste) de ticketing_api en Cloud Run sobre
# AlloyDB: apagado por defecto, privado, con su propia identidad, por la VPC y solo para quien lo usa.
# Y la regla de costes: lo que cobra por existir lleva la etiqueta que el barrido sabe borrar.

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

  mock_resource "google_alloydb_cluster" {
    override_during = plan
    defaults = {
      name = "projects/genaipocs-test/locations/europe-west4/clusters/genaipocs-dev-vector-db"
    }
  }

  mock_resource "google_alloydb_instance" {
    override_during = plan
    defaults = {
      public_ip_address = "198.51.100.10"
      psc_instance_config = {
        service_attachment_link = "https://www.googleapis.com/compute/v1/projects/tenant/regions/europe-west4/serviceAttachments/alloydb"
      }
    }
  }

  mock_resource "google_compute_address" {
    override_during = plan
    defaults = {
      address = "10.20.0.5"
      id      = "projects/genaipocs-test/regions/europe-west4/addresses/genaipocs-dev-vector-db"
    }
  }
}

mock_provider "google-beta" {}

override_resource {
  target          = google_service_account.ticketing
  override_during = plan
  values = {
    email  = "api@genaipocs-test.iam.gserviceaccount.com"
    member = "serviceAccount:api@genaipocs-test.iam.gserviceaccount.com"
    name   = "projects/genaipocs-test/serviceAccounts/api@genaipocs-test.iam.gserviceaccount.com"
  }
}

override_resource {
  target          = google_service_account.mcp_servers["catalog"]
  override_during = plan
  values = {
    email  = "catalog@genaipocs-test.iam.gserviceaccount.com"
    member = "serviceAccount:catalog@genaipocs-test.iam.gserviceaccount.com"
    name   = "projects/genaipocs-test/serviceAccounts/catalog@genaipocs-test.iam.gserviceaccount.com"
  }
}

override_resource {
  target          = google_service_account.mcp_servers["ticketing"]
  override_during = plan
  values = {
    email  = "ticketing@genaipocs-test.iam.gserviceaccount.com"
    member = "serviceAccount:ticketing@genaipocs-test.iam.gserviceaccount.com"
    name   = "projects/genaipocs-test/serviceAccounts/ticketing@genaipocs-test.iam.gserviceaccount.com"
  }
}

override_resource {
  target          = google_service_account.mcp_servers["refunds"]
  override_during = plan
  values = {
    email  = "refunds@genaipocs-test.iam.gserviceaccount.com"
    member = "serviceAccount:refunds@genaipocs-test.iam.gserviceaccount.com"
    name   = "projects/genaipocs-test/serviceAccounts/refunds@genaipocs-test.iam.gserviceaccount.com"
  }
}

override_resource {
  target          = google_service_account.a2a["knowledge"]
  override_during = plan
  values = {
    email  = "knowledge@genaipocs-test.iam.gserviceaccount.com"
    member = "serviceAccount:knowledge@genaipocs-test.iam.gserviceaccount.com"
    name   = "projects/genaipocs-test/serviceAccounts/knowledge@genaipocs-test.iam.gserviceaccount.com"
  }
}

# Todo explícito: `terraform test` también carga el terraform.tfvars local.
variables {
  project_id                = "genaipocs-test"
  billing_account           = "000000-000000-000000"
  budget_email              = "alertas@genaipocs.example"
  developer_members         = []
  retrieval_enabled         = false
  edge_enabled              = false
  observability_enabled     = false
  identity_platform_enabled = false
  firestore_enabled         = true
  ticketing_api_url         = ""
  ephemeral_expires_on      = "2027-01-20t18-00z"
  mcp_services_enabled      = true
  mcp_image                 = "ghcr.io/sergiovelmay/genaipocs-mcp-servers@sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  a2a_enabled               = true
  a2a_specialists           = ["knowledge"]
  a2a_image                 = "ghcr.io/sergiovelmay/genaipocs-agents@sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  services_vpc_enabled      = true
  vector_db_enabled         = true
  vector_db_subscription    = "TRIAL"
  vector_db_client_cidr     = "203.0.113.7/32"
  ticketing_enabled         = true
  ticketing_image           = "ghcr.io/sergiovelmay/genaipocs-ticketing-api@sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
}

run "off_by_default" {
  command = plan

  variables {
    services_vpc_enabled = false
    vector_db_enabled    = false
    ticketing_enabled    = false
  }

  assert {
    condition = (
      length(google_cloud_run_v2_service.ticketing) == 0
      && length(google_service_account.ticketing) == 0
      && length(google_compute_network.scale) == 0
      && length(google_compute_forwarding_rule.vector_db) == 0
      && output.ticketing == null
    )
    error_message = "Sin los interruptores no hay servicio, identidad, red ni endpoint."
  }
}

run "image_must_be_pinned_by_digest" {
  command = plan

  variables {
    ticketing_image = "ghcr.io/sergiovelmay/genaipocs-ticketing-api:gcp-latest"
  }

  expect_failures = [var.ticketing_image]
}

run "needs_the_database_and_the_vpc" {
  command = plan

  variables {
    services_vpc_enabled = false
  }

  expect_failures = [google_cloud_run_v2_service.ticketing]
}

run "private_service_with_its_own_identity" {
  command = plan

  assert {
    condition = (
      !google_cloud_run_v2_service.ticketing[0].invoker_iam_disabled
      && google_cloud_run_v2_service.ticketing[0].template[0].scaling[0].min_instance_count == 0
      && google_cloud_run_v2_service.ticketing[0].template[0].service_account == "api@genaipocs-test.iam.gserviceaccount.com"
      && google_cloud_run_v2_service.ticketing[0].template[0].vpc_access[0].egress == "PRIVATE_RANGES_ONLY"
    )
    error_message = "Privado con IAM, a cero en reposo, con su cuenta y solo el tráfico privado por la VPC."
  }

  assert {
    condition = {
      for e in google_cloud_run_v2_service.ticketing[0].template[0].containers[0].env : e.name => e.value
      if startswith(e.name, "POSTGRES__")
      } == {
      POSTGRES__HOST     = "10.20.0.5"
      POSTGRES__USER     = "api@genaipocs-test.iam"
      POSTGRES__DATABASE = "postgres"
      POSTGRES__AUTH     = "gcp"
      POSTGRES__SSL      = "require"
    }
    error_message = "Entra por el endpoint privado, con IAM y TLS, y sin contraseña."
  }

  assert {
    condition     = toset([for r in google_project_iam_member.ticketing : r.role]) == toset(["roles/alloydb.databaseUser", "roles/serviceusage.serviceUsageConsumer"])
    error_message = "En el proyecto solo puede entrar en AlloyDB (sin telemetría, nada más)."
  }

  assert {
    condition     = length(coalesce(google_alloydb_user.ticketing[0].database_roles, [])) == 0
    error_message = "Sin roles de base de datos: los permisos los da grant_alloydb_users.py."
  }
}

run "only_mcp_servers_and_specialists_call_it" {
  command = plan

  assert {
    condition = { for k, m in google_cloud_run_v2_service_iam_member.ticketing_invoker : k => m.member } == {
      mcp-catalog   = "serviceAccount:catalog@genaipocs-test.iam.gserviceaccount.com"
      mcp-ticketing = "serviceAccount:ticketing@genaipocs-test.iam.gserviceaccount.com"
      mcp-refunds   = "serviceAccount:refunds@genaipocs-test.iam.gserviceaccount.com"
      a2a-knowledge = "serviceAccount:knowledge@genaipocs-test.iam.gserviceaccount.com"
    }
    error_message = "ticketing_api no comprueba de quién es un pedido: solo la llaman las identidades de las tools."
  }

  assert {
    condition = alltrue([
      for s in [google_cloud_run_v2_service.mcp["catalog"], google_cloud_run_v2_service.mcp["refunds"], google_cloud_run_v2_service.a2a["knowledge"]] :
      ({ for e in s.template[0].containers[0].env : e.name => e.value })["TICKETING_API__BASE_URL"] == "https://genaipocs-dev-ticketing-123456789012.europe-west4.run.app"
      && ({ for e in s.template[0].containers[0].env : e.name => e.value })["TICKETING_API__IDENTITY"] == "gcp"
    ])
    error_message = "Los clientes reciben la dirección y mandan su ID token."
  }

  assert {
    condition     = !contains([for e in google_cloud_run_v2_service.mcp["gateway"].template[0].containers[0].env : e.name], "TICKETING_API__BASE_URL")
    error_message = "El gateway no llama a ticketing_api."
  }
}

# El barrido solo borra lo que lleva layer = ephemeral: con `base`, un recurso de pago olvidado
# seguiría cobrando (pasaba con los cinco hasta la 15.6).
run "what_bills_by_the_hour_is_ephemeral" {
  command = plan

  variables {
    memorystore_enabled = true
    event_log_enabled   = true
  }

  assert {
    condition = alltrue([
      for labels in [
        google_alloydb_cluster.vector_db[0].labels,
        google_alloydb_instance.vector_db[0].labels,
        google_compute_forwarding_rule.vector_db[0].labels,
        google_memorystore_instance.scale[0].labels,
        google_managed_kafka_cluster.log[0].labels,
      ] : labels["layer"] == "ephemeral" && labels["expires_on"] == "2027-01-20t18-00z"
    ])
    error_message = "Todo lo que cobra por horas lleva layer = ephemeral y su caducidad."
  }

  assert {
    condition     = google_cloud_run_v2_service.ticketing[0].labels["layer"] == "base"
    error_message = "Lo que escala a cero sigue en la capa base."
  }
}
