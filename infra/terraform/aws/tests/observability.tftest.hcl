# 13.5: observabilidad de AWS con X-Ray Transaction Search. Plan simulado (sin credenciales ni coste).
#
#   terraform test   (en infra/terraform/aws; lo ejecuta la CI)

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "000000000000"
      arn        = "arn:aws:iam::000000000000:user/genaipocs-test"
    }
  }

  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}"
    }
  }
}

variables {
  budget_email = "alertas@genaipocs.example"
}

run "off_by_default" {
  command = plan

  assert {
    condition     = length(aws_xray_trace_segment_destination.logs) == 0 && length(aws_cloudwatch_log_group.app) == 0
    error_message = "La observabilidad tiene coste por uso: apagada por defecto."
  }
}

run "transaction_search_sends_spans_to_cloudwatch_logs" {
  command = plan

  variables {
    observability_enabled = true
  }

  assert {
    condition     = aws_xray_trace_segment_destination.logs[0].destination == "CloudWatchLogs"
    error_message = "Sin Transaction Search, X-Ray traduce los spans y pierde los atributos gen_ai.*."
  }

  assert {
    condition     = strcontains(one(aws_cloudwatch_metric_alarm.llm_cost_runaway[0].metric_query).expression, "FROM SCHEMA(\"Genaipocs/GenAI\", \"service.name\")")
    error_message = "Sin SCHEMA, la alarma suma el coste por servicio y por agente: cuenta el doble."
  }

  assert {
    condition     = aws_cloudwatch_log_group.app[0].retention_in_days == 14 && aws_cloudwatch_log_group.metrics[0].retention_in_days == 3
    error_message = "Retenciones cortas: los logs se cobran por GB y mes."
  }
}
