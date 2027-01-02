# Fase 11.7: observabilidad en AWS (X-Ray con Transaction Search + CloudWatch + alarmas).
# Desactivado por defecto (observability_enabled). Coste: CloudWatch Logs 0,54 $/GB ingerido y
# ~0,03 $/GB-mes almacenado (retención de 14 días); métricas personalizadas EMF 0,30 $/métrica-mes
# (cada combinación de dimensiones es una métrica: por eso el collector las limita); trazas de
# X-Ray por Transaction Search se cobran como logs (grupo aws/spans) y el 1 % se indexa gratis.
# Las alarmas, 0,10 $/mes por métrica; las de Metrics Insights, por cada métrica que analizan.
# Transaction Search activa además Application Signals: sus logs ocupan la mitad que los spans.
#
# El código no cambia: el collector (infra/otel/collector-aws.yaml) envía las trazas por
# OTLP al endpoint de X-Ray y las métricas como EMF a CloudWatch Logs.

locals {
  observability = var.observability_enabled ? 1 : 0
  metrics_ns    = "Genaipocs/GenAI"
}

resource "aws_cloudwatch_log_group" "app" {
  count             = local.observability
  name              = "/genaipocs/${var.environment}/app"
  retention_in_days = 14 # Los logs JSON llevan trace_id: se salta de un error a su traza.
}

# El exporter awsemf escribe aquí y CloudWatch extrae las métricas (Embedded Metric Format).
resource "aws_cloudwatch_log_group" "metrics" {
  count             = local.observability
  name              = "/genaipocs/${var.environment}/metrics"
  retention_in_days = 3 # Solo hacen falta hasta que CloudWatch extrae la métrica.
}

# Vista de las trazas con error (equivale a filtrar `error=true` en Jaeger). Sin X-Ray Insights:
# la detección de anomalías tiene coste y aquí la hacen las alarmas de SLO.
resource "aws_xray_group" "errors" {
  count             = local.observability
  group_name        = "${local.name}-errors"
  filter_expression = "fault = true OR error = true"

  insights_configuration {
    insights_enabled      = false
    notifications_enabled = false
  }
}

# X-Ray Transaction Search (13.5): los spans van al grupo de logs `aws/spans` con todos sus
# atributos (gen_ai.* sin traducir) y se consultan con Logs Insights; el 1 % se indexa como
# resumen de traza gratis (regla `Default`, sin gestionar aquí). Antes era un pendiente manual
# (`aws xray update-trace-segment-destination`); X-Ray necesita además permiso para escribir en
# los grupos de logs. Al apagar la observabilidad, el destino vuelve a X-Ray.
data "aws_iam_policy_document" "xray_transaction_search" {
  statement {
    sid     = "TransactionSearchXRayAccess"
    actions = ["logs:PutLogEvents"]
    principals {
      type        = "Service"
      identifiers = ["xray.amazonaws.com"]
    }
    resources = [
      "arn:aws:logs:${var.region}:${data.aws_caller_identity.current.account_id}:log-group:aws/spans:*",
      "arn:aws:logs:${var.region}:${data.aws_caller_identity.current.account_id}:log-group:/aws/application-signals/data:*",
    ]
    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values   = ["arn:aws:xray:${var.region}:${data.aws_caller_identity.current.account_id}:*"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_cloudwatch_log_resource_policy" "xray_transaction_search" {
  count           = local.observability
  policy_name     = "${local.name}-xray-transaction-search"
  policy_document = data.aws_iam_policy_document.xray_transaction_search.json
}

# Ojo: destruirlo solo lo quita del estado; la cuenta sigue en CloudWatchLogs (medido en la 13.5).
# Para volver: aws xray update-trace-segment-destination --destination XRay
resource "aws_xray_trace_segment_destination" "logs" {
  count       = local.observability
  destination = "CloudWatchLogs"
  depends_on  = [aws_cloudwatch_log_resource_policy.xray_transaction_search]
}

# Permisos mínimos del collector (sidecar en ECS o DaemonSet en EKS, fase 13).
data "aws_iam_policy_document" "otel_collector" {
  statement {
    sid = "Traces"
    actions = [
      "xray:PutTraceSegments",
      "xray:PutTelemetryRecords",
      "xray:PutSpans",
      "xray:GetSamplingRules",
      "xray:GetSamplingTargets",
    ]
    resources = ["*"] # X-Ray no admite permisos por recurso en estas acciones.
  }

  statement {
    sid     = "LogsAndEmfMetrics"
    actions = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
    # Más el canal de evaluación (12.P6, online_eval.tf), al que escribe por el endpoint OTLP.
    resources = [
      for g in concat(aws_cloudwatch_log_group.app, aws_cloudwatch_log_group.metrics, aws_cloudwatch_log_group.agent_eval) :
      "${g.arn}:*"
    ]
  }
}

resource "aws_iam_policy" "otel_collector" {
  count  = local.observability
  name   = "${local.name}-otel-collector"
  policy = data.aws_iam_policy_document.otel_collector.json
}

resource "aws_sns_topic" "alerts" {
  count = local.observability
  name  = "${local.name}-alerts"
}

resource "aws_sns_topic_subscription" "alerts_email" {
  count     = local.observability
  topic_arn = aws_sns_topic.alerts[0].arn
  protocol  = "email"
  endpoint  = var.budget_email
}

# Las mismas alertas que en Prometheus (domain/slo.py). Dos de muestra con CloudWatch Metrics
# Insights (SQL sobre las métricas EMF): suman las series de todos los servicios.

resource "aws_cloudwatch_metric_alarm" "llm_cost_runaway" {
  count               = local.observability
  alarm_name          = "${local.name}-llm-cost-runaway"
  alarm_description   = "Gasto en modelos al triple del presupuesto diario (docs/runbook-incidentes.md#coste)."
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  # 15 min de gasto proyectado a un día: x96.
  threshold          = var.llm_daily_budget_eur * 3 / 96
  treat_missing_data = "notBreaching"
  alarm_actions      = [aws_sns_topic.alerts[0].arn]

  metric_query {
    id    = "cost"
    label = "Coste del modelo en 15 min (€)"
    # SCHEMA fija un solo juego de dimensiones: el collector publica el coste dos veces, por
    # servicio y por servicio y agente, y sin él la suma cuenta el doble (medido en la 13.5).
    expression  = "SELECT SUM(\"genaipocs.llm.cost\") FROM SCHEMA(\"${local.metrics_ns}\", \"service.name\")"
    period      = 900
    return_data = true
  }
}

resource "aws_cloudwatch_metric_alarm" "outbox_backlog" {
  count               = local.observability
  alarm_name          = "${local.name}-outbox-backlog"
  alarm_description   = "Eventos atascados en el outbox: los casos no avanzan (docs/runbook-incidentes.md#outbox)."
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  threshold           = 100
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts[0].arn]

  metric_query {
    id          = "backlog"
    label       = "Eventos sin publicar"
    expression  = "SELECT MAX(\"genaipocs.outbox.backlog\") FROM \"${local.metrics_ns}\""
    period      = 300
    return_data = true
  }
}
