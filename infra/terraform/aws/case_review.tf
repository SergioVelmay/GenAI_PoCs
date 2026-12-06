# Pasada 9.P1: espera humana con SLA en Step Functions (`infra/stepfunctions/case_review.asl.json`).
#
#   Azure                               AWS                                  GCP (9.G5)
#   Durable Functions (9.P2)            Step Functions Standard              Workflows
#   WaitForExternalEvent + timer        .waitForTaskToken + TimeoutSeconds   await_callback + timeout
#   Service Bus trigger                 EventBridge Pipes (SQS, con filtro)  Eventarc (Pub/Sub)
#
# case-outcomes ─Pipe (solo pending_approval, solo ids)─▶ máquina de estados ─▶ aviso con token en
# case-review_requests ─▶ operaciones decide con SendTaskSuccess (o vence el plazo) ─▶ case-reviews,
# que aplica el rol `review` del worker. La máquina no decide nada (regla 6): el dominio valida la
# decisión y decide qué significa que venza el plazo (`CaseReviewService.expire`).
#
# Coste: Standard se paga por transición (~0,025 $ por 1.000; las 4.000 primeras del mes, gratis;
# ~5 por caso pendiente) y una ejecución que espera no consume nada; Pipes, ~0,40 $ por millón de
# peticiones (las filtradas no se cobran); SQS por petición. ~0 $ en reposo. Desactivado por
# defecto (`case_review_enabled`).

locals {
  case_review = var.case_review_enabled ? 1 : 0
  # Nombre de cola = sqs.queue_name(topic): los puntos pasan a guiones (y el guion bajo se queda).
  case_review_queues = var.case_review_enabled ? {
    outcomes        = "case-outcomes"
    review_requests = "case-review_requests"
    reviews         = "case-reviews"
  } : {}
  case_review_name = "${local.name}-case-review"
  case_review_pipe = jsondecode(file("${path.module}/../../stepfunctions/case_review.pipe.json"))
  account_id       = data.aws_caller_identity.current.account_id
}

# ---------- Colas (con DLQ: el adaptador SQS la busca en la redrive policy) ----------

resource "aws_sqs_queue" "case_review_dlq" {
  for_each                  = local.case_review_queues
  name                      = "${each.value}-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

resource "aws_sqs_queue" "case_review" {
  for_each                   = local.case_review_queues
  name                       = each.value
  visibility_timeout_seconds = 60
  receive_wait_time_seconds  = 10
  # Los avisos esperan a operaciones todo lo que permite SQS (14 días); el resto, el defecto.
  message_retention_seconds = each.key == "review_requests" ? 1209600 : 345600
  sqs_managed_sse_enabled   = true

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.case_review_dlq[each.key].arn
    maxReceiveCount     = var.max_deliveries
  })
}

# ---------- Máquina de estados ----------

data "aws_iam_policy_document" "case_review_sfn_trust" {
  count = local.case_review
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["states.amazonaws.com"]
    }
    # Diputado confundido: solo esta máquina (ARN por nombre, sin ciclo con el recurso).
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values   = ["arn:aws:states:${var.region}:${local.account_id}:stateMachine:${local.case_review_name}"]
    }
  }
}

resource "aws_iam_role" "case_review_sfn" {
  count              = local.case_review
  name               = "${local.case_review_name}-sfn"
  assume_role_policy = data.aws_iam_policy_document.case_review_sfn_trust[0].json
}

data "aws_iam_policy_document" "case_review_sfn" {
  count = local.case_review
  # Solo enviar: el aviso a operaciones y el resultado a case-reviews.
  statement {
    actions = ["sqs:SendMessage"]
    resources = [
      aws_sqs_queue.case_review["review_requests"].arn,
      aws_sqs_queue.case_review["reviews"].arn,
    ]
  }
  # Entrega de logs de Step Functions (las acciones de log delivery no admiten recurso).
  statement {
    actions = [
      "logs:CreateLogDelivery",
      "logs:GetLogDelivery",
      "logs:UpdateLogDelivery",
      "logs:DeleteLogDelivery",
      "logs:ListLogDeliveries",
      "logs:PutResourcePolicy",
      "logs:DescribeResourcePolicies",
      "logs:DescribeLogGroups",
    ]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "case_review_sfn" {
  count  = local.case_review
  role   = aws_iam_role.case_review_sfn[0].id
  policy = data.aws_iam_policy_document.case_review_sfn[0].json
}

resource "aws_cloudwatch_log_group" "case_review" {
  count             = local.case_review
  name              = "/aws/vendedlogs/states/${local.case_review_name}"
  retention_in_days = 14
}

resource "aws_sfn_state_machine" "case_review" {
  count = local.case_review
  name  = local.case_review_name
  # Standard: .waitForTaskToken no existe en Express y la espera puede durar hasta un año.
  type     = "STANDARD"
  role_arn = aws_iam_role.case_review_sfn[0].arn

  definition = templatefile("${path.module}/../../stepfunctions/case_review.asl.json", {
    requests_queue_url = aws_sqs_queue.case_review["review_requests"].url
    reviews_queue_url  = aws_sqs_queue.case_review["reviews"].url
    sla_seconds        = var.review_sla_seconds
  })

  # Solo errores y sin datos de la ejecución (como LOG_ERRORS_ONLY en Workflows): ni ids ni tokens.
  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.case_review[0].arn}:*"
    include_execution_data = false
    level                  = "ERROR"
  }

  depends_on = [aws_iam_role_policy.case_review_sfn]
}

# ---------- Pipe: case-outcomes → máquina de estados ----------

locals {
  case_review_pipe_name = "${local.name}-case-outcomes"
}

data "aws_iam_policy_document" "case_review_pipe_trust" {
  count = local.case_review
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["pipes.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values   = ["arn:aws:pipes:${var.region}:${local.account_id}:pipe/${local.case_review_pipe_name}"]
    }
  }
}

resource "aws_iam_role" "case_review_pipe" {
  count              = local.case_review
  name               = "${local.case_review_pipe_name}-pipe"
  assume_role_policy = data.aws_iam_policy_document.case_review_pipe_trust[0].json
}

data "aws_iam_policy_document" "case_review_pipe" {
  count = local.case_review
  statement {
    actions   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
    resources = [aws_sqs_queue.case_review["outcomes"].arn]
  }
  statement {
    actions   = ["states:StartExecution"]
    resources = [aws_sfn_state_machine.case_review[0].arn]
  }
}

resource "aws_iam_role_policy" "case_review_pipe" {
  count  = local.case_review
  role   = aws_iam_role.case_review_pipe[0].id
  policy = data.aws_iam_policy_document.case_review_pipe[0].json
}

resource "aws_pipes_pipe" "case_outcomes" {
  count    = local.case_review
  name     = local.case_review_pipe_name
  role_arn = aws_iam_role.case_review_pipe[0].arn
  source   = aws_sqs_queue.case_review["outcomes"].arn
  target   = aws_sfn_state_machine.case_review[0].arn

  source_parameters {
    sqs_queue_parameters {
      batch_size = 1
    }
    # Solo los casos pendientes arrancan una ejecución (Eventarc no filtra por el contenido: en
    # GCP, el workflow arranca siempre y termina en el primer paso).
    filter_criteria {
      filter {
        pattern = jsonencode(local.case_review_pipe.filter)
      }
    }
  }

  target_parameters {
    # Solo ids y estado: el borrador (`reply`) no entra en el historial de la ejecución.
    input_template = local.case_review_pipe.input_template
    step_function_state_machine_parameters {
      invocation_type = "FIRE_AND_FORGET"
    }
  }

  depends_on = [aws_iam_role_policy.case_review_pipe]
}

# ---------- Quién decide ----------
# SendTaskSuccess no admite permisos por recurso (la llave es el token, que solo viaja en el
# aviso): se da con "*" a la consola de operaciones, a la que se adjunta esta política en la
# fase 13. Sin SendTaskFailure: rechazar es `approve: false`, no un fallo de la tarea.
data "aws_iam_policy_document" "case_reviewer" {
  count = local.case_review
  statement {
    actions   = ["states:SendTaskSuccess"]
    resources = ["*"]
  }
  statement {
    actions = [
      "sqs:ReceiveMessage",
      "sqs:DeleteMessage",
      "sqs:ChangeMessageVisibility",
      "sqs:GetQueueAttributes",
      "sqs:GetQueueUrl",
    ]
    resources = [aws_sqs_queue.case_review["review_requests"].arn]
  }
}

resource "aws_iam_policy" "case_reviewer" {
  count       = local.case_review
  name        = "${local.name}-case-reviewer"
  description = "Consola de operaciones: leer avisos de revisión y devolver la decisión (9.P1)."
  policy      = data.aws_iam_policy_document.case_reviewer[0].json
}
