# Pasada 12.P5: evaluación online gestionada del booking agent con AgentCore Evaluations.
# Desactivado por defecto (online_eval_enabled = false) y solo con el agente en AgentCore Runtime
# (agentcore_enabled + agentcore_container_uri). Coste: los evaluadores predefinidos cobran por
# evaluación (tokens del juez del servicio); el freno es el muestreo de la especificación.
#
# Qué se juzga y cuánto NO se escribe aquí: sale de evals/online/booking-agent.yaml, traducido a
# generated/online_eval.json por `rag_evals.llmops.online_eval --update` (la CI comprueba que está
# al día). Equivalencias: Foundry (script provision_foundry_online_eval.py) y Agent Platform
# (online_eval.tf del módulo de GCP).
#
# El servicio juzga lo que hay en CloudWatch Logs: necesita el contenido (prompts y respuestas)
# de los turnos, que nuestros collectors borran de los spans. Lo pone el canal de evaluación
# (12.P6): con TELEMETRY__EVAL_AGENT, el agente evaluado emite cada llamada al modelo, redactada,
# como evento gen_ai.client.inference.operation.details, y el collector la escribe por OTLP en el
# log group agent-eval (7 días), que se añade aquí a las fuentes.
#
# Hueco del AWS Emulator 1.0.569: crea la configuración, pero DeleteOnlineEvaluationConfig
# responde NotImplemented: se prueba con mock_provider (tests/online_eval.tftest.hcl).

locals {
  online_eval      = var.online_eval_enabled && local.agentcore_runtime == 1 ? 1 : 0
  online_eval_spec = jsondecode(file("${path.module}/generated/online_eval.json"))
}

# ---------- Canal de evaluación (12.P6): el único sitio con contenido, y por poco tiempo ----------

resource "aws_cloudwatch_log_group" "agent_eval" {
  count = local.online_eval
  name  = "/genaipocs/${var.environment}/agent-eval"
  # Lo justo para que el servicio evalúe las sesiones (se cierran a los 15 min) y para revisar
  # un veredicto raro; los resultados viven en su propio log group.
  retention_in_days = 7
}

# ---------- Rol que asume el servicio para leer las trazas y escribir los resultados ----------

data "aws_iam_policy_document" "online_eval_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["bedrock-agentcore.amazonaws.com"]
    }
    # Diputado confundido: solo evaluadores y configuraciones de evaluación de esta cuenta y región
    # (la confianza que da la guía de AgentCore Evaluations).
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:ResourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values = [
        "arn:aws:bedrock-agentcore:${var.region}:${data.aws_caller_identity.current.account_id}:evaluator/*",
        "arn:aws:bedrock-agentcore:${var.region}:${data.aws_caller_identity.current.account_id}:online-evaluation-config/*",
      ]
    }
  }
}

resource "aws_iam_role" "online_eval" {
  count              = local.online_eval
  name               = "${local.name}-online-eval"
  assume_role_policy = data.aws_iam_policy_document.online_eval_trust.json
}

# Sin bedrock:InvokeModel: los evaluadores predefinidos usan el modelo del servicio; solo los
# personalizados (LLM como juez propio) invocan modelos con este rol.
data "aws_iam_policy_document" "online_eval" {
  count = local.online_eval
  statement {
    # Consultas de Logs Insights: StartQuery no se puede limitar a un grupo cuando la consulta
    # abarca varios (la guía da "*").
    sid       = "ReadTraces"
    actions   = ["logs:DescribeLogGroups", "logs:StartQuery", "logs:GetQueryResults"]
    resources = ["*"]
  }
  statement {
    sid     = "WriteResults"
    actions = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [
      "arn:aws:logs:${var.region}:${data.aws_caller_identity.current.account_id}:log-group:/aws/bedrock-agentcore/evaluations/*",
    ]
  }
  statement {
    # Índices de Transaction Search sobre aws/spans (session.id, trace_id) para reconstruir sesiones.
    sid     = "IndexSpans"
    actions = ["logs:DescribeIndexPolicies", "logs:PutIndexPolicy"]
    resources = [
      "arn:aws:logs:${var.region}:${data.aws_caller_identity.current.account_id}:log-group:aws/spans",
      "arn:aws:logs:${var.region}:${data.aws_caller_identity.current.account_id}:log-group:aws/spans:*",
    ]
  }
}

resource "aws_iam_role_policy" "online_eval" {
  count  = local.online_eval
  name   = "online-eval"
  role   = aws_iam_role.online_eval[0].id
  policy = data.aws_iam_policy_document.online_eval[0].json
}

# ---------- La configuración: qué trazas, qué evaluadores y qué muestra ----------

resource "aws_bedrockagentcore_online_evaluation_config" "booking" {
  count                         = local.online_eval
  online_evaluation_config_name = local.online_eval_spec.name
  description                   = local.online_eval_spec.description
  evaluation_execution_role_arn = aws_iam_role.online_eval[0].arn
  enable_on_create              = true

  data_source_config {
    cloudwatch_logs {
      # Spans (Transaction Search), los logs del propio Runtime y el canal de evaluación.
      log_group_names = [
        "aws/spans",
        "/aws/bedrock-agentcore/runtimes/${aws_bedrockagentcore_agent_runtime.booking[0].agent_runtime_id}-DEFAULT",
        aws_cloudwatch_log_group.agent_eval[0].name,
      ]
      # En AgentCore Runtime, service.name es <runtime>.<endpoint>.
      service_names = ["${local.agentcore_name}.DEFAULT"]
    }
  }

  dynamic "evaluator" {
    for_each = local.online_eval_spec.evaluators
    content {
      evaluator_id = evaluator.value
    }
  }

  rule {
    sampling_config {
      sampling_percentage = local.online_eval_spec.sampling_percentage
    }
    session_config {
      session_timeout_minutes = local.online_eval_spec.session_timeout_minutes
    }
  }

  # Sin permisos, la configuración se crearía pero cada evaluación fallaría.
  depends_on = [aws_iam_role_policy.online_eval]
}
