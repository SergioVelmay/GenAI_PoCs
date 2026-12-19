# Regresión: el rol de los workers de ECS (fase 10.6) daba permiso sobre `<project>-<environment>-*`
# y las colas llevan el nombre lógico del topic (`support-emails`, `case-*`): AccessDenied en AWS.
# Plan simulado, sin credenciales ni coste.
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
  budget_email          = "alertas@genaipocs.example"
  queue_workers_enabled = true
  queue_worker_image    = "000000000000.dkr.ecr.eu-north-1.amazonaws.com/genaipocs-orchestrator:test"
}

run "worker_role_covers_the_logical_queue_names" {
  command = plan

  assert {
    condition = toset(data.aws_iam_policy_document.queue_worker_task[0].statement[0].resources) == toset([
      "arn:aws:sqs:eu-north-1:000000000000:support-emails*",
      "arn:aws:sqs:eu-north-1:000000000000:case-*",
    ])
    error_message = "El worker necesita las colas por su nombre lógico (y sus DLQ), sin prefijo."
  }

  assert {
    condition     = aws_sqs_queue.support_emails[0].name == "support-emails"
    error_message = "La cola que consume el triaje es la del topic support.emails."
  }
}
