# Fase 15.4: plan simulado (sin credenciales, sin red, sin coste) del retrieval en Cloud Run:
# apagado por defecto, imagen de GHCR por digest, escala a cero, Firestore y Gemini en la región, y el
# collector como sidecar solo con la observabilidad activa.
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

  # Explícito: `terraform test` también carga el terraform.tfvars local, que puede tenerlo activo.
  variables {
    retrieval_enabled = false
  }

  assert {
    condition     = length(google_cloud_run_v2_service.retrieval) == 0
    error_message = "El retrieval debe estar apagado por defecto (la CI no crea nada)."
  }
}

run "needs_an_image" {
  command = plan

  variables {
    retrieval_enabled = true
    firestore_enabled = true
    retrieval_image   = ""
  }

  assert {
    condition     = length(google_cloud_run_v2_service.retrieval) == 0
    error_message = "Sin retrieval_image no se crea el servicio."
  }
}

run "image_must_be_pinned_by_digest" {
  command = plan

  variables {
    retrieval_enabled = true
    firestore_enabled = true
    retrieval_image   = "ghcr.io/sergiovelmay/genaipocs-retrieval:gcp-latest"
  }

  expect_failures = [var.retrieval_image]
}

run "needs_firestore" {
  command = plan

  variables {
    retrieval_enabled = true
    firestore_enabled = false
    retrieval_image   = "ghcr.io/sergiovelmay/genaipocs-retrieval@sha256:dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
  }

  expect_failures = [google_cloud_run_v2_service.retrieval]
}

run "retrieval_on_firestore_scales_to_zero" {
  command = plan

  variables {
    retrieval_enabled     = true
    firestore_enabled     = true
    observability_enabled = false
    retrieval_image       = "ghcr.io/sergiovelmay/genaipocs-retrieval@sha256:dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
  }

  assert {
    condition     = google_cloud_run_v2_service.retrieval[0].template[0].scaling[0].min_instance_count == 0 && google_cloud_run_v2_service.retrieval[0].template[0].containers[0].resources[0].cpu_idle
    error_message = "Escala a cero y CPU solo durante las peticiones: 0 € en reposo."
  }

  assert {
    condition     = google_cloud_run_v2_service.retrieval[0].template[0].containers[0].image == "ghcr.io/sergiovelmay/genaipocs-retrieval@sha256:dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
    error_message = "La imagen es la de GHCR fijada por digest."
  }

  assert {
    condition = alltrue([
      for e in [
        { name = "RETRIEVAL__BACKEND", value = "gcp_firestore" },
        { name = "RETRIEVAL__EMBEDDINGS", value = "gcp" },
        { name = "GEMINI__LOCATION", value = "europe-west4" },
        { name = "GCP_FIRESTORE__DATABASE", value = "(default)" },
        { name = "TELEMETRY__EXPORTER", value = "none" },
      ] : contains([for v in google_cloud_run_v2_service.retrieval[0].template[0].containers[0].env : { name = v.name, value = v.value }], e)
    ])
    error_message = "Firestore con los embeddings de Gemini en la región (la multirregión eu no los sirve), como la ingesta; sin collector no se exporta."
  }

  assert {
    condition     = length(google_cloud_run_v2_service.retrieval[0].template[0].containers) == 1
    error_message = "Sin observabilidad no hay sidecar."
  }

  assert {
    condition     = google_cloud_run_v2_service.retrieval[0].ingress == "INGRESS_TRAFFIC_ALL" && !google_cloud_run_v2_service.retrieval[0].invoker_iam_disabled
    error_message = "Con IAM: sin roles/run.invoker, 403 antes de llegar al contenedor."
  }
}

run "collector_sidecar_with_observability" {
  command = plan

  variables {
    retrieval_enabled     = true
    firestore_enabled     = true
    observability_enabled = true
    retrieval_image       = "ghcr.io/sergiovelmay/genaipocs-retrieval@sha256:dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
  }

  assert {
    condition     = length(google_cloud_run_v2_service.retrieval[0].template[0].containers) == 2 && google_cloud_run_v2_service.retrieval[0].template[0].containers[1].name == "collector"
    error_message = "Con observabilidad, el collector va como sidecar."
  }

  assert {
    condition     = tolist(google_cloud_run_v2_service.retrieval[0].template[0].containers[0].depends_on) == tolist(["collector"])
    error_message = "El retrieval arranca cuando el collector está listo."
  }

  assert {
    condition     = strcontains(google_cloud_run_v2_service.retrieval[0].template[0].containers[1].image, "@sha256:") && tolist(google_cloud_run_v2_service.retrieval[0].template[0].containers[1].args) == tolist(["--config=env:OTELCOL_CONFIG"])
    error_message = "Collector fijado por digest y con la configuración de infra/otel por variable de entorno."
  }

  assert {
    condition     = contains([for v in google_cloud_run_v2_service.retrieval[0].template[0].containers[0].env : v.value if v.name == "TELEMETRY__OTLP_ENDPOINT"], "http://127.0.0.1:4318")
    error_message = "La aplicación manda OTLP al sidecar por 127.0.0.1."
  }
}

run "collector_from_another_registry_is_rejected" {
  command = plan

  variables {
    retrieval_enabled     = true
    firestore_enabled     = true
    observability_enabled = true
    retrieval_image       = "ghcr.io/sergiovelmay/genaipocs-retrieval@sha256:dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
    collector_image       = "otel/opentelemetry-collector-contrib:0.167.0@sha256:ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"
  }

  expect_failures = [var.collector_image]
}
