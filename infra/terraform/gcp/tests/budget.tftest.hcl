# Fase 15.1: plan simulado (sin credenciales, sin red, sin coste) de la capa base: presupuesto
# mensual de 1 €, presupuesto de la fase con periodo propio, avisos por Pub/Sub y etiquetas de
# capa (base por defecto; efímera con caducidad apta para GCP).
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

  mock_resource "google_pubsub_topic" {
    # El id del tema se conoce en el plan: así se puede comprobar a qué tema avisa el presupuesto.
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

run "monthly_budget_by_default" {
  command = plan

  # Explícito: terraform test también lee el terraform.tfvars local, que sí define la fase.
  variables {
    phase_budget = null
  }

  assert {
    condition     = google_billing_budget.monthly.amount[0].specified_amount[0].units == "1"
    error_message = "La capa sin coste del checkpoint S→13: 1 € por mes natural."
  }

  assert {
    condition     = tolist([for r in google_billing_budget.monthly.threshold_rules : r.threshold_percent if r.spend_basis == "CURRENT_SPEND"]) == tolist([0.5, 0.9, 1.0])
    error_message = "Alertas de gasto real al 50, 90 y 100 %."
  }

  assert {
    condition     = google_billing_budget.monthly.budget_filter[0].credit_types_treatment == "EXCLUDE_ALL_CREDITS"
    error_message = "El presupuesto mide el gasto bruto."
  }

  assert {
    condition     = google_billing_budget.monthly.all_updates_rule[0].pubsub_topic == "projects/genaipocs-test/topics/billing.budget-alerts"
    error_message = "Los avisos llegan también por Pub/Sub."
  }

  assert {
    condition     = google_pubsub_topic_iam_member.budget_alerts_publisher.member == "serviceAccount:billing-budget-alert@system.gserviceaccount.com"
    error_message = "Cloud Billing necesita publicar en el tema."
  }

  assert {
    condition     = length(google_billing_budget.phase) == 0
    error_message = "Sin phase_budget no hay presupuesto de fase."
  }

  assert {
    condition     = local.labels.layer == "base" && !contains(keys(local.ephemeral_labels), "expires_on")
    error_message = "Capa base por defecto; sin caducidad, lo efímero no lleva expires_on."
  }
}

run "phase_budget_and_ephemeral_labels" {
  command = plan

  variables {
    phase_budget = {
      limit      = 11
      start_date = "2026-12-19"
      end_date   = "2027-03-31"
    }
    ephemeral_expires_on = "2026-12-20t18-00z"
  }

  assert {
    condition     = google_billing_budget.phase[0].amount[0].specified_amount[0].units == "11"
    error_message = "Tope de la fase: 1 € de la capa base + 10 € de la efímera."
  }

  assert {
    condition = (
      google_billing_budget.phase[0].budget_filter[0].custom_period[0].start_date[0].day == 19 &&
      google_billing_budget.phase[0].budget_filter[0].custom_period[0].end_date[0].year == 2027 &&
      google_billing_budget.phase[0].budget_filter[0].custom_period[0].end_date[0].month == 3
    )
    error_message = "El periodo propio sale de las fechas AAAA-MM-DD."
  }

  assert {
    condition     = google_billing_budget.phase[0].budget_filter[0].calendar_period == null
    error_message = "Periodo propio en lugar del mes natural."
  }

  assert {
    condition     = local.ephemeral_labels.layer == "ephemeral" && local.ephemeral_labels.expires_on == "2026-12-20t18-00z"
    error_message = "Etiquetas de la capa efímera con su caducidad."
  }
}

run "rejects_expiry_not_valid_as_gcp_label" {
  command = plan

  variables {
    ephemeral_expires_on = "2026-12-20T18:00:00Z"
  }

  expect_failures = [var.ephemeral_expires_on]
}

run "rejects_phase_budget_ending_before_start" {
  command = plan

  variables {
    phase_budget = {
      limit      = 11
      start_date = "2027-03-31"
      end_date   = "2026-12-19"
    }
  }

  expect_failures = [var.phase_budget]
}
