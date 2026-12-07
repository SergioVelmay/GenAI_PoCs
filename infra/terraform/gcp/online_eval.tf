# Pasada 12.P5: evaluación online gestionada del booking agent con los Online Monitors de Agent
# Platform (recurso `onlineEvaluators`). Desactivado por defecto (online_eval_enabled = false) y
# solo con el agente en Agent Runtime (agent_platform_enabled + agent_platform_runtime_image).
# Coste: las métricas predefinidas cobran por evaluación (tokens del juez del servicio); los frenos
# son el muestreo y el tope por ejecución de la especificación.
#
# Qué se juzga y cuánto sale de evals/online/booking-agent.yaml, traducido a
# generated/online_eval.json por `rag_evals.llmops.online_eval --update` (la CI comprueba que está
# al día). Equivalencias: AgentCore Evaluations (online_eval.tf de AWS) y Foundry (script
# provision_foundry_online_eval.py).
#
# El servicio lee Cloud Trace y Cloud Logging cada ~10 minutos y necesita el contenido de los
# turnos en eventos `gen_ai.client.inference.operation.details` (convención GenAI 1.39.0 o
# posterior), que nuestros collectors borran de los spans. Los pone el canal de evaluación (12.P6):
# con TELEMETRY__EVAL_AGENT, el agente evaluado emite cada llamada al modelo, redactada, por el
# pipeline de logs del collector; la Telemetry API usa el nombre del evento como logName. Un sink
# la lleva a un bucket propio de 7 días y una exclusión la saca de _Default (30 días).
# Lo ejecuta el agente de servicio de Vertex AI del proyecto (P4SA), sin cuenta propia.

locals {
  online_eval      = var.online_eval_enabled && local.agent_platform_runtime == 1 ? 1 : 0
  online_eval_spec = jsondecode(file("${path.module}/generated/online_eval.json"))
  # Filtro de Cloud Logging del canal (el logName que pone la Telemetry API).
  agent_eval_filter = "log_id(\"gen_ai.client.inference.operation.details\")"
}

# ---------- Canal de evaluación (12.P6): el único sitio con contenido, y por poco tiempo ----------

# Al destruirlo queda 7 días en DELETE_REQUESTED y el id no se puede reutilizar mientras tanto.
resource "google_logging_project_bucket_config" "agent_eval" {
  count = local.online_eval

  project        = var.project_id
  location       = "global"
  bucket_id      = "${local.name}-agent-eval"
  description    = "Canal de evaluación (12.P6): contenido redactado del agente evaluado."
  retention_days = 7
}

# Mismo proyecto: el sink no necesita permisos sobre el bucket.
resource "google_logging_project_sink" "agent_eval" {
  count = local.online_eval

  name        = "${local.name}-agent-eval"
  destination = "logging.googleapis.com/${google_logging_project_bucket_config.agent_eval[0].id}"
  filter      = local.agent_eval_filter
}

# Las exclusiones del proyecto se aplican al sink _Default: el contenido no se queda 30 días.
resource "google_logging_project_exclusion" "agent_eval" {
  count = local.online_eval

  name        = "${local.name}-agent-eval-default"
  description = "Canal de evaluación (12.P6): solo en su bucket de 7 días, no en _Default."
  filter      = local.agent_eval_filter
}

resource "google_vertex_ai_online_evaluator" "booking" {
  count        = local.online_eval
  region       = local.agent_runtime_region
  display_name = local.online_eval_spec.display_name
  # Inmutable: filtra las trazas por cloud.resource_id = el motor del agente.
  agent_resource = google_vertex_ai_reasoning_engine.booking[0].id

  config {
    max_evaluated_samples_per_run = local.online_eval_spec.max_evaluated_samples_per_run
    random_sampling {
      percentage = local.online_eval_spec.sampling_percentage
    }
  }

  cloud_observability {
    open_telemetry {
      semconv_version = local.online_eval_spec.semconv_version
    }
    # Turno a turno, como el juez de la 12.3 y los evaluadores de AWS y Azure. Las métricas
    # predefinidas tienen que coincidir con el ámbito (las de sesión son multi_turn_*).
    trace_scope {}
    # Los eventos con el contenido están en el bucket del canal, no en _Default.
    log_view = "${google_logging_project_bucket_config.agent_eval[0].id}/views/_AllLogs"
  }

  depends_on = [google_logging_project_sink.agent_eval]

  dynamic "metric_sources" {
    for_each = local.online_eval_spec.metrics
    content {
      metric = jsonencode({ predefinedMetricSpec = { metricSpecName = metric_sources.value } })
    }
  }
}
