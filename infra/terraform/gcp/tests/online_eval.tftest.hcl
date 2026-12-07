# Pasada 12.P5: plan simulado (sin credenciales, sin red, sin coste) del Online Monitor de Agent
# Platform. `terraform validate` no evalúa los recursos con count = 0; este plan sí. Las métricas y
# el muestreo salen de generated/online_eval.json (la especificación común).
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

  # El id del motor se conoce tras el apply: `override_during = plan` lo fija en el plan.
  mock_resource "google_vertex_ai_reasoning_engine" {
    override_during = plan
    defaults = {
      id   = "projects/genaipocs-test/locations/europe-west4/reasoningEngines/987"
      name = "projects/123456789012/locations/europe-west4/reasoningEngines/987"
    }
  }
}

mock_provider "google-beta" {}

override_resource {
  target          = google_logging_project_bucket_config.agent_eval
  override_during = plan
  values = {
    id = "projects/genaipocs-test/locations/global/buckets/genaipocs-dev-agent-eval"
  }
}

variables {
  project_id                   = "genaipocs-test"
  billing_account              = "000000-000000-000000"
  budget_email                 = "alertas@genaipocs.example"
  agent_platform_enabled       = true
  agent_platform_runtime_image = "europe-west4-docker.pkg.dev/genaipocs-test/agents/booking:test"
}

run "online_eval_disabled_by_default" {
  command = plan

  assert {
    condition     = length(google_vertex_ai_online_evaluator.booking) == 0 && length(google_logging_project_bucket_config.agent_eval) == 0 && output.online_eval == null
    error_message = "Sin online_eval_enabled no hay Online Monitor ni coste."
  }
}

run "no_runtime_means_nothing_to_evaluate" {
  command = plan

  variables {
    online_eval_enabled          = true
    agent_platform_runtime_image = ""
  }

  assert {
    condition     = length(google_vertex_ai_online_evaluator.booking) == 0
    error_message = "Sin el agente en Agent Runtime no hay trazas que evaluar."
  }
}

run "monitor_follows_the_common_spec" {
  command = plan

  variables {
    online_eval_enabled = true
  }

  assert {
    condition = (
      google_vertex_ai_online_evaluator.booking[0].agent_resource == "projects/genaipocs-test/locations/europe-west4/reasoningEngines/987"
      && google_vertex_ai_online_evaluator.booking[0].region == "europe-west4"
    )
    error_message = "Evalúa el motor del booking agent, en su región."
  }

  assert {
    condition = (
      google_vertex_ai_online_evaluator.booking[0].config[0].random_sampling[0].percentage == 10
      && google_vertex_ai_online_evaluator.booking[0].config[0].max_evaluated_samples_per_run == "10"
    )
    error_message = "10 % de las trazas y como mucho 10 por ejecución (60 por hora entre ~6 ejecuciones)."
  }

  assert {
    condition = (
      tolist([for m in google_vertex_ai_online_evaluator.booking[0].metric_sources : jsondecode(m.metric).predefinedMetricSpec.metricSpecName])
      == tolist(["final_response_quality_v1", "hallucination_v1", "tool_use_quality_v1", "safety_v1"])
    )
    error_message = "Una métrica predefinida de ámbito de traza por criterio de la especificación."
  }

  assert {
    condition = (
      google_vertex_ai_online_evaluator.booking[0].cloud_observability[0].open_telemetry[0].semconv_version == "1.39.0"
      && length(google_vertex_ai_online_evaluator.booking[0].cloud_observability[0].trace_scope) == 1
    )
    error_message = "Ámbito de traza (turno a turno) con la convención GenAI 1.39.0."
  }

  assert {
    condition = (
      google_logging_project_bucket_config.agent_eval[0].retention_days == 7
      && google_logging_project_sink.agent_eval[0].filter == google_logging_project_exclusion.agent_eval[0].filter
      && google_logging_project_sink.agent_eval[0].filter == "log_id(\"gen_ai.client.inference.operation.details\")"
      && google_logging_project_sink.agent_eval[0].destination == "logging.googleapis.com/projects/genaipocs-test/locations/global/buckets/genaipocs-dev-agent-eval"
      && google_vertex_ai_online_evaluator.booking[0].cloud_observability[0].log_view == "projects/genaipocs-test/locations/global/buckets/genaipocs-dev-agent-eval/views/_AllLogs"
    )
    error_message = "Canal de evaluación (12.P6): bucket de 7 días, fuera de _Default, y la vista que lee el monitor."
  }
}
