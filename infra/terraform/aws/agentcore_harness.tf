# Pasada 7.P4, carril A en AWS: el Knowledge & Booking Agent como AgentCore harness (agente
# definido por configuración; sustituto de Bedrock Agents clásico, en mantenimiento desde el
# 30-07-2026). Desactivado por defecto (agentcore_harness_enabled = false). Sin cargo propio: se
# pagan los tokens del modelo y la microVM de cada sesión (AgentCore Runtime).
#
# La definición (prompt, inline functions, allowedTools, maxIterations) sale del mismo AgentSpec
# que el emulador local: services/booking_agent/contracts/agentcore_harness.json, generado con
#   uv run python -m booking_agent.flavors.agentcore_harness --update
# Las tools son inline functions: el harness devuelve cada llamada al backend, que las ejecuta
# con la identidad del cliente. Por eso el rol del harness no toca datos de Genaipocs.

locals {
  agentcore_harness          = var.agentcore_harness_enabled ? 1 : 0
  agentcore_harness_contract = jsondecode(file("${path.module}/../../../services/booking_agent/contracts/agentcore_harness.json"))
  # [a-zA-Z][a-zA-Z0-9_]{0,39}
  agentcore_harness_name = replace("${local.name}_booking_harness", "-", "_")
}

resource "aws_iam_role" "agentcore_harness" {
  count              = local.agentcore_harness
  name               = "${local.name}-agentcore-harness"
  assume_role_policy = data.aws_iam_policy_document.agentcore_trust.json
}

# Mínimo privilegio sobre la política de ejemplo de AWS: solo el perfil de inferencia elegido,
# logs y trazas del Runtime e identidad de carga de trabajo. Sin memoria, Gateway, Browser ni
# Code Interpreter (no se usan) y sin sts:AssumeRole (un `additionalParams` de LiteLLM podría
# intentar cambiar de rol).
data "aws_iam_policy_document" "agentcore_harness" {
  count = local.agentcore_harness
  statement {
    sid     = "Models"
    actions = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
    resources = [
      "arn:aws:bedrock:${var.region}:${data.aws_caller_identity.current.account_id}:inference-profile/${var.agentcore_harness_model_id}",
      # El perfil `eu.` enruta a modelos de varias regiones de la UE.
      "arn:aws:bedrock:*::foundation-model/*",
    ]
  }
  statement {
    sid       = "ManagedImage"
    actions   = ["ecr-public:GetAuthorizationToken", "sts:GetServiceBearerToken"]
    resources = ["*"]
  }
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogGroup", "logs:DescribeLogStreams", "logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["arn:aws:logs:${var.region}:${data.aws_caller_identity.current.account_id}:log-group:/aws/bedrock-agentcore/runtimes/*"]
  }
  statement {
    sid       = "Traces"
    actions   = ["xray:PutTraceSegments", "xray:PutTelemetryRecords", "xray:GetSamplingRules", "xray:GetSamplingTargets"]
    resources = ["*"]
  }
  statement {
    sid       = "Metrics"
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"
      values   = ["bedrock-agentcore"]
    }
  }
  statement {
    sid     = "WorkloadIdentity"
    actions = ["bedrock-agentcore:GetWorkloadAccessToken", "bedrock-agentcore:GetWorkloadAccessTokenForJWT"]
    resources = [
      "arn:aws:bedrock-agentcore:${var.region}:${data.aws_caller_identity.current.account_id}:workload-identity-directory/default",
      "arn:aws:bedrock-agentcore:${var.region}:${data.aws_caller_identity.current.account_id}:workload-identity-directory/default/workload-identity/harness_${local.agentcore_harness_name}-*",
    ]
  }
}

resource "aws_iam_role_policy" "agentcore_harness" {
  count  = local.agentcore_harness
  role   = aws_iam_role.agentcore_harness[0].id
  policy = data.aws_iam_policy_document.agentcore_harness[0].json
}

resource "aws_bedrockagentcore_harness" "booking" {
  count              = local.agentcore_harness
  harness_name       = local.agentcore_harness_name
  execution_role_arn = aws_iam_role.agentcore_harness[0].arn
  max_iterations     = local.agentcore_harness_contract.maxIterations
  # Solo nuestras inline functions: sin la lista, el modelo tendría `shell` y los ficheros.
  allowed_tools = local.agentcore_harness_contract.allowedTools

  model {
    bedrock_model_config {
      model_id = var.agentcore_harness_model_id
    }
  }

  dynamic "system_prompt" {
    for_each = local.agentcore_harness_contract.systemPrompt
    content {
      text = system_prompt.value.text
    }
  }

  dynamic "tool" {
    for_each = local.agentcore_harness_contract.tools
    content {
      type = tool.value.type
      name = tool.value.name
      config {
        inline_function {
          description  = tool.value.config.inlineFunction.description
          input_schema = jsonencode(tool.value.config.inlineFunction.inputSchema)
        }
      }
    }
  }

  # Las preferencias son nuestras (PreferenceStore); el historial, de la sesión.
  memory {
    disabled {}
  }

  depends_on = [aws_iam_role_policy.agentcore_harness]
}

# Quién invoca: el backend del agente (fase 13). Invocar exige InvokeHarness E InvokeAgentRuntime
# sobre el ARN del harness. Nunca InvokeAgentRuntimeCommand: ejecutaría comandos en la microVM sin
# pasar por el modelo.
data "aws_iam_policy_document" "agentcore_harness_invoke" {
  count = local.agentcore_harness
  statement {
    sid       = "InvokeHarness"
    actions   = ["bedrock-agentcore:InvokeHarness", "bedrock-agentcore:InvokeAgentRuntime"]
    resources = [aws_bedrockagentcore_harness.booking[0].arn]
  }
}

resource "aws_iam_policy" "agentcore_harness_invoke" {
  count       = local.agentcore_harness
  name        = "${local.name}-agentcore-harness-invoke"
  description = "Invocar el AgentCore harness del Knowledge & Booking Agent (7.P4)."
  policy      = data.aws_iam_policy_document.agentcore_harness_invoke[0].json
}
