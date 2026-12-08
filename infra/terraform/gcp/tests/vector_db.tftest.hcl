# Pasada 4.P3: plan simulado (sin credenciales, sin red, sin coste) de AlloyDB para PgRetrieval:
# PSC sin VPC, IP pública para una IP, solo IAM y TLS obligatorio.
#
#   terraform test   (en infra/terraform/gcp; lo ejecuta la CI)

mock_provider "google" {
  mock_data "google_project" {
    defaults = {
      number = "123456789012"
    }
  }

  mock_resource "google_service_account" {
    override_during = plan
    defaults = {
      email  = "genaipocs-dev-app@genaipocs-test.iam.gserviceaccount.com"
      member = "serviceAccount:genaipocs-dev-app@genaipocs-test.iam.gserviceaccount.com"
      name   = "projects/genaipocs-test/serviceAccounts/genaipocs-dev-app@genaipocs-test.iam.gserviceaccount.com"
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
    }
  }
}

mock_provider "google-beta" {}

variables {
  project_id        = "genaipocs-test"
  billing_account   = "000000-000000-000000"
  budget_email      = "alertas@genaipocs.example"
  developer_members = ["user:sergio@genaipocs.example"]
}

run "vector_db_disabled_by_default" {
  command = plan

  assert {
    condition     = length(google_alloydb_cluster.vector_db) == 0 && output.vector_db == null
    error_message = "Sin vector_db_enabled no hay clúster (coste por horas) ni output."
  }

  assert {
    condition     = contains(var.services, "alloydb.googleapis.com")
    error_message = "La API de AlloyDB se habilita en var.services."
  }
}

run "vector_db_needs_a_client_ip" {
  command = plan

  variables {
    vector_db_enabled = true
  }

  expect_failures = [google_alloydb_instance.vector_db]
}

run "psc_cluster_with_iam_tls_and_a_single_ip" {
  command = plan

  variables {
    vector_db_enabled     = true
    vector_db_client_cidr = "203.0.113.7/32"
  }

  assert {
    condition = (
      google_alloydb_cluster.vector_db[0].database_version == "POSTGRES_17"
      && one(google_alloydb_cluster.vector_db[0].psc_config).psc_enabled
      && google_alloydb_instance.vector_db[0].availability_type == "ZONAL"
      && one(google_alloydb_instance.vector_db[0].machine_config).cpu_count == 2
    )
    error_message = "PostgreSQL 17 con PSC (sin VPC) y una primaria zonal de 2 vCPU."
  }

  assert {
    condition = (
      google_alloydb_instance.vector_db[0].database_flags["alloydb.iam_authentication"] == "on"
      && one(one(google_alloydb_instance.vector_db[0].client_connection_config).ssl_config).ssl_mode == "ENCRYPTED_ONLY"
      && !one(google_alloydb_instance.vector_db[0].client_connection_config).require_connectors
    )
    error_message = "Solo IAM, TLS obligatorio y conexión directa sin Auth Proxy."
  }

  assert {
    condition = (
      one(google_alloydb_instance.vector_db[0].network_config).enable_public_ip
      && one(one(google_alloydb_instance.vector_db[0].network_config).authorized_external_networks).cidr_range == "203.0.113.7/32"
    )
    error_message = "IP pública solo para la red autorizada."
  }

  assert {
    condition = (
      google_alloydb_user.app[0].user_id == "genaipocs-dev-app@genaipocs-test.iam"
      && google_alloydb_user.developers["sergio@genaipocs.example"].database_roles == tolist(["alloydbsuperuser"])
      && length(google_project_iam_member.vector_db_login) == 4
    )
    error_message = "Usuarios IAM (la app sin .gserviceaccount.com) y permiso de login para app y desarrolladores."
  }

  assert {
    condition     = output.vector_db.host == "198.51.100.10" && output.vector_db.database == "postgres"
    error_message = "El output da POSTGRES__HOST y la base de datos por defecto de AlloyDB."
  }
}

run "trial_cluster_uses_the_free_8_vcpu_shape" {
  command = plan

  variables {
    vector_db_enabled      = true
    vector_db_client_cidr  = "203.0.113.7/32"
    vector_db_subscription = "TRIAL"
  }

  assert {
    condition = (
      google_alloydb_cluster.vector_db[0].subscription_type == "TRIAL"
      && one(google_alloydb_instance.vector_db[0].machine_config).cpu_count == 8
    )
    error_message = "El clúster de prueba gratuito es de 8 vCPU."
  }
}
