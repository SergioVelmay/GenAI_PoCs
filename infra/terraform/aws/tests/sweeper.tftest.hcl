# Fase 13.3: plan simulado (sin credenciales, sin red, sin coste) de la red de seguridad de costes:
# Lambda del barrido, disparadores (Scheduler cada hora y aviso del presupuesto por SNS) y IAM que
# solo deja borrar lo etiquetado layer = ephemeral.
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

  # ARN conocidos en el plan para leer las políticas ya renderizadas.
  mock_resource "aws_cloudwatch_log_group" {
    override_during = plan
    defaults = {
      arn = "arn:aws:logs:eu-north-1:000000000000:log-group:/aws/lambda/genaipocs-dev-sweeper"
    }
  }

  mock_resource "aws_sns_topic" {
    override_during = plan
    defaults = {
      arn = "arn:aws:sns:eu-north-1:000000000000:genaipocs-dev-sweeper-budget"
    }
  }

  mock_resource "aws_lambda_function" {
    override_during = plan
    defaults = {
      arn = "arn:aws:lambda:eu-north-1:000000000000:function:genaipocs-dev-sweeper"
    }
  }

  mock_resource "aws_iam_role" {
    override_during = plan
    defaults = {
      arn = "arn:aws:iam::000000000000:role/mock"
    }
  }
}

variables {
  budget_email = "alertas@genaipocs.example"
}

run "sweeper_disabled_by_default" {
  command = plan

  assert {
    condition     = length(aws_lambda_function.sweeper) == 0 && length(aws_scheduler_schedule.sweeper) == 0
    error_message = "Sin sweeper_enabled no hay Lambda ni disparadores."
  }

  assert {
    condition     = alltrue([for n in aws_budgets_budget.this["monthly"].notification : n.subscriber_sns_topic_arns == null || length(n.subscriber_sns_topic_arns) == 0])
    error_message = "Sin barrido, los avisos del presupuesto solo van por correo."
  }
}

run "sweeper_lambda_reads_the_monthly_budget_and_deletes_by_default" {
  command = plan

  variables {
    sweeper_enabled = true
  }

  assert {
    condition = aws_lambda_function.sweeper[0].environment[0].variables == tomap({
      SWEEPER__CLOUD           = "aws"
      SWEEPER__AWS_BUDGET_NAME = "genaipocs-dev-monthly"
      SWEEPER__AWS_PROJECT     = "genaipocs"
      SWEEPER__AWS_ENVIRONMENT = "dev"
      SWEEPER__KILL_RATIO      = "0.9"
      SWEEPER__APPLY           = "true"
    })
    error_message = "Adaptador aws, presupuesto monthly, umbral del 90 % y borrado por defecto (13.7)."
  }

  assert {
    condition     = aws_lambda_function.sweeper[0].handler == "cloud_sweeper.aws.handler" && aws_lambda_function.sweeper[0].runtime == "python3.12" && tolist(aws_lambda_function.sweeper[0].architectures) == tolist(["arm64"])
    error_message = "Handler del adaptador de AWS, Python 3.12 en Graviton."
  }

  assert {
    condition     = aws_lambda_function.sweeper[0].timeout >= 180
    error_message = "Caben las tres pasadas de borrado con 60 s entre ellas."
  }

  assert {
    condition     = aws_scheduler_schedule.sweeper[0].schedule_expression == "rate(1 hour)" && aws_scheduler_schedule.sweeper[0].target[0].arn == aws_lambda_function.sweeper[0].arn
    error_message = "Scheduler cada hora contra la Lambda del barrido."
  }

  assert {
    condition = alltrue([
      for n in aws_budgets_budget.this["monthly"].notification :
      n.notification_type != "ACTUAL" || tolist(n.subscriber_sns_topic_arns) == tolist([aws_sns_topic.sweeper_budget[0].arn])
    ])
    error_message = "Cada aviso real del monthly despierta al barrido por SNS."
  }

  assert {
    condition     = aws_sns_topic_subscription.sweeper_budget[0].protocol == "lambda" && aws_lambda_permission.sweeper_budget[0].principal == "sns.amazonaws.com"
    error_message = "SNS invoca la Lambda con un permiso propio."
  }
}

run "sweeper_dry_run_on_request" {
  command = plan

  variables {
    sweeper_enabled = true
    sweeper_apply   = false
  }

  assert {
    condition     = aws_lambda_function.sweeper[0].environment[0].variables["SWEEPER__APPLY"] == "false"
    error_message = "sweeper_apply = false vuelve al simulacro."
  }
}

run "sweeper_can_delete_only_ephemeral_resources" {
  command = plan

  variables {
    sweeper_enabled = true
    sweeper_apply   = true
  }

  assert {
    condition     = aws_lambda_function.sweeper[0].environment[0].variables["SWEEPER__APPLY"] == "true"
    error_message = "sweeper_apply = true pasa a borrado."
  }

  assert {
    condition = one([
      for s in jsondecode(aws_iam_role_policy.sweeper[0].policy).Statement : s
      if s.Sid == "BorrarSoloLoEfimero"
    ]).Condition.StringEquals["aws:ResourceTag/layer"] == "ephemeral"
    error_message = "IAM solo deja borrar recursos con layer = ephemeral."
  }

  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_role_policy.sweeper[0].policy).Statement :
      s.Sid == "BorrarSoloLoEfimero" || alltrue([for a in flatten([s.Action]) : !strcontains(a, "Delete") && !strcontains(a, "Release")])
    ])
    error_message = "Ninguna otra sentencia permite borrar."
  }

  assert {
    condition     = one([for s in jsondecode(aws_iam_role_policy.sweeper[0].policy).Statement : s if s.Sid == "Presupuesto"]).Resource == "arn:aws:budgets::000000000000:budget/genaipocs-dev-monthly"
    error_message = "Solo lee el presupuesto monthly."
  }
}

run "kill_ratio_out_of_range" {
  command = plan

  variables {
    sweeper_enabled           = true
    sweeper_budget_kill_ratio = 0
  }

  expect_failures = [var.sweeper_budget_kill_ratio]
}

run "expiry_needs_a_time_zone" {
  command = plan

  variables {
    ephemeral_expires_on = "2026-12-21T20:00:00"
  }

  expect_failures = [var.ephemeral_expires_on]
}
