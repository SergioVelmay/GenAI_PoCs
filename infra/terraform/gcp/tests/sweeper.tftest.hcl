# Fase 15.2: plan simulado (sin credenciales, sin red, sin coste) del barrido de costes en Cloud
# Run functions: apagado por defecto, simulacro aunque esté encendido, permisos acotados y los
# dos disparadores (Scheduler y el aviso del presupuesto).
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

  mock_resource "google_pubsub_topic" {
    override_during = plan
    defaults = {
      id = "projects/genaipocs-test/topics/billing.budget-alerts"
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

  # Explícito: terraform test también lee el terraform.tfvars local, que sí lo enciende.
  variables {
    sweeper_enabled = false
  }

  assert {
    condition     = length(google_cloudfunctions2_function.sweeper) == 0 && output.sweeper == null
    error_message = "El barrido no se despliega sin sweeper_enabled (la CI no construye nada)."
  }

  assert {
    condition     = contains(var.services, "cloudasset.googleapis.com") && contains(var.services, "cloudscheduler.googleapis.com")
    error_message = "Las APIs del barrido se habilitan con la capa base (habilitarlas es gratis)."
  }
}

run "dry_run_when_enabled" {
  command = plan

  variables {
    sweeper_enabled = true
  }

  assert {
    condition     = google_cloudfunctions2_function.sweeper[0].service_config[0].environment_variables["SWEEPER__APPLY"] == "false"
    error_message = "Encendido, el barrido empieza en simulacro."
  }

  assert {
    condition = (
      google_cloudfunctions2_function.sweeper[0].service_config[0].environment_variables["SWEEPER__CLOUD"] == "gcp" &&
      google_cloudfunctions2_function.sweeper[0].service_config[0].environment_variables["SWEEPER__GCP_BUDGET_NAME"] == "genaipocs-dev-phase" &&
      google_cloudfunctions2_function.sweeper[0].service_config[0].environment_variables["SWEEPER__KILL_RATIO"] == "0.9"
    )
    error_message = "La función lee el presupuesto de la fase con el umbral del 90 %."
  }

  assert {
    condition = (
      google_cloudfunctions2_function.sweeper[0].build_config[0].entry_point == "sweeper" &&
      google_cloudfunctions2_function.sweeper[0].service_config[0].max_instance_count == 1 &&
      google_cloudfunctions2_function.sweeper[0].service_config[0].min_instance_count == 0
    )
    error_message = "Una sola instancia (dos pasadas a la vez se pisarían) y escala a cero."
  }

  assert {
    condition     = google_pubsub_subscription.sweeper_budget[0].topic == "projects/genaipocs-test/topics/billing.budget-alerts"
    error_message = "La suscripción push escucha el tema de los avisos del presupuesto."
  }

  assert {
    condition     = google_cloud_scheduler_job.sweeper[0].schedule == "0 * * * *" && google_cloud_scheduler_job.sweeper[0].time_zone == "Etc/UTC"
    error_message = "La pasada de caducidades corre cada hora en UTC (como expires_on)."
  }

  assert {
    condition     = google_cloud_run_v2_service_iam_member.sweeper_invoker[0].role == "roles/run.invoker"
    error_message = "Solo la cuenta del barrido puede invocar la función (sin acceso público)."
  }
}

run "least_privilege" {
  command = plan

  variables {
    sweeper_enabled = true
  }

  assert {
    condition     = contains(google_project_iam_custom_role.sweeper[0].permissions, "cloudasset.assets.searchAllResources")
    error_message = "El barrido necesita buscar por etiquetas en Cloud Asset Inventory."
  }

  assert {
    condition = length([
      for p in google_project_iam_custom_role.sweeper[0].permissions : p
      if startswith(p, "resourcemanager.") || startswith(p, "billing.") || startswith(p, "iam.")
    ]) == 0
    error_message = "Ningún permiso sobre el proyecto, la facturación ni IAM."
  }

  assert {
    condition = alltrue([
      for p in google_project_iam_custom_role.sweeper[0].permissions :
      p == "cloudasset.assets.searchAllResources" || endswith(p, ".delete") || p == "compute.forwardingRules.pscDelete"
    ])
    error_message = "Aparte de buscar, solo permisos de borrado."
  }
}

run "apply_and_ratio_are_explicit" {
  command = plan

  variables {
    sweeper_enabled    = true
    sweeper_apply      = true
    sweeper_kill_ratio = 0.5
  }

  assert {
    condition = (
      google_cloudfunctions2_function.sweeper[0].service_config[0].environment_variables["SWEEPER__APPLY"] == "true" &&
      google_cloudfunctions2_function.sweeper[0].service_config[0].environment_variables["SWEEPER__KILL_RATIO"] == "0.5"
    )
    error_message = "sweeper_apply y sweeper_kill_ratio llegan a la función."
  }
}

run "rejects_kill_ratio_out_of_range" {
  command = plan

  variables {
    sweeper_kill_ratio = 0
  }

  expect_failures = [var.sweeper_kill_ratio]
}
