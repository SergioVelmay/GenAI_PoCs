# Pasada 9.P1: plan simulado (sin credenciales, sin red, sin coste) de la espera humana con SLA en
# Step Functions. El apply real contra el AWS Emulator está en tests-emulator/ y la ejecución de
# la máquina, en services/orchestrator/tests/test_case_review_sfn_emulator.py.
#
#   terraform test   (en infra/terraform/aws; lo ejecuta la CI)

# Las URL y ARN se conocen tras el apply: `override_during = plan` las fija en el plan para poder
# leer la definición ya renderizada.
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

  mock_resource "aws_sqs_queue" {
    override_during = plan
    defaults = {
      arn = "arn:aws:sqs:eu-north-1:000000000000:mock"
      url = "https://sqs.eu-north-1.amazonaws.com/000000000000/mock"
    }
  }

  mock_resource "aws_cloudwatch_log_group" {
    override_during = plan
    defaults = {
      arn = "arn:aws:logs:eu-north-1:000000000000:log-group:/aws/vendedlogs/states/mock"
    }
  }

  mock_resource "aws_iam_role" {
    override_during = plan
    defaults = {
      arn = "arn:aws:iam::000000000000:role/mock"
    }
  }

  mock_resource "aws_sfn_state_machine" {
    override_during = plan
    defaults = {
      arn = "arn:aws:states:eu-north-1:000000000000:stateMachine:mock"
    }
  }
}

variables {
  budget_email = "alertas@genaipocs.example"
}

run "disabled_by_default" {
  command = plan

  assert {
    condition     = length(aws_sfn_state_machine.case_review) == 0 && length(aws_sqs_queue.case_review) == 0
    error_message = "Sin case_review_enabled no se crea nada."
  }

  assert {
    condition     = output.case_review == null
    error_message = "Sin espera de revisión no hay output."
  }
}

run "queues_follow_the_logical_topic_names" {
  command = plan

  variables {
    case_review_enabled = true
  }

  assert {
    condition = toset([for q in aws_sqs_queue.case_review : q.name]) == toset([
      "case-outcomes", "case-review_requests", "case-reviews",
    ])
    error_message = "Las colas son sqs.queue_name(topic): case.outcomes, case.review_requests y case.reviews."
  }

  assert {
    condition     = toset([for q in aws_sqs_queue.case_review_dlq : q.name]) == toset(["case-outcomes-dlq", "case-review_requests-dlq", "case-reviews-dlq"])
    error_message = "Cada cola tiene su DLQ (el adaptador SQS la busca en la redrive policy)."
  }
}

run "standard_state_machine_with_sla_and_quiet_logs" {
  command = plan

  variables {
    case_review_enabled = true
    review_sla_seconds  = 3600
  }

  assert {
    condition     = aws_sfn_state_machine.case_review[0].type == "STANDARD"
    error_message = ".waitForTaskToken solo existe en Standard."
  }

  assert {
    condition = (
      jsondecode(aws_sfn_state_machine.case_review[0].definition).States.WaitForDecision.TimeoutSeconds == "{% 3600 %}"
      && jsondecode(aws_sfn_state_machine.case_review[0].definition).States.WaitForDecision.Resource == "arn:aws:states:::sqs:sendMessage.waitForTaskToken"
    )
    error_message = "La espera lleva el SLA de review_sla_seconds y el token."
  }

  assert {
    condition     = !strcontains(aws_sfn_state_machine.case_review[0].definition, "$${")
    error_message = "No queda ninguna variable de la plantilla sin sustituir."
  }

  assert {
    condition = (
      aws_sfn_state_machine.case_review[0].logging_configuration[0].level == "ERROR"
      && aws_sfn_state_machine.case_review[0].logging_configuration[0].include_execution_data == false
    )
    error_message = "Logs solo de errores y sin datos de la ejecución (ni ids ni tokens)."
  }
}

run "pipe_starts_only_pending_cases_with_ids_only" {
  command = plan

  variables {
    case_review_enabled = true
  }

  assert {
    condition     = jsondecode(aws_pipes_pipe.case_outcomes[0].source_parameters[0].filter_criteria[0].filter[0].pattern) == { body = { status = ["pending_approval"] } }
    error_message = "Solo los casos pendientes de aprobación arrancan una ejecución."
  }

  assert {
    condition = (
      !strcontains(aws_pipes_pipe.case_outcomes[0].target_parameters[0].input_template, "reply")
      && strcontains(aws_pipes_pipe.case_outcomes[0].target_parameters[0].input_template, "<$.body.case_id>")
    )
    error_message = "El borrador no entra en el historial de la ejecución: solo ids y estado."
  }

  assert {
    condition     = aws_pipes_pipe.case_outcomes[0].target_parameters[0].step_function_state_machine_parameters[0].invocation_type == "FIRE_AND_FORGET"
    error_message = "Standard solo admite invocación asíncrona desde Pipes."
  }
}

run "least_privilege" {
  command = plan

  variables {
    case_review_enabled = true
  }

  assert {
    condition     = data.aws_iam_policy_document.case_review_sfn[0].statement[0].actions == toset(["sqs:SendMessage"])
    error_message = "La máquina solo envía: el aviso y el resultado."
  }

  assert {
    condition = (
      data.aws_iam_policy_document.case_reviewer[0].statement[0].actions == toset(["states:SendTaskSuccess"])
      && !contains(flatten([for s in data.aws_iam_policy_document.case_reviewer[0].statement : tolist(s.actions)]), "states:SendTaskFailure")
    )
    error_message = "Operaciones devuelve la decisión con SendTaskSuccess; rechazar no es un fallo de la tarea."
  }

  assert {
    condition     = contains(data.aws_iam_policy_document.case_review_sfn_trust[0].statement[0].condition[*].variable, "aws:SourceArn")
    error_message = "Confianza limitada a esta máquina (diputado confundido)."
  }
}

run "sla_out_of_range_is_rejected" {
  command = plan

  variables {
    case_review_enabled = true
    review_sla_seconds  = 30
  }

  expect_failures = [var.review_sla_seconds]
}
