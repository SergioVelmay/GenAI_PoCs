# Fase 13.3: red de seguridad de costes en AWS. Desactivada por defecto (sweeper_enabled).
#
#   etiquetas de Terraform (layer = base | ephemeral, expires_on) ─▶ Lambda cada hora (EventBridge
#   Scheduler) y con cada aviso real del presupuesto monthly (SNS) ─▶ borra lo efímero caducado y,
#   si el gasto pasa de sweeper_budget_kill_ratio, toda la capa efímera. Nunca la base.
#
#   Azure (14 A.9)                         AWS (13.3)                              GCP (15)
#   Function App Flex + temporizador       Lambda (zip) + EventBridge Scheduler    Cloud Run job + Scheduler
#   rol propio: */read + */delete          IAM: borrar solo con aws:ResourceTag/    (la 15)
#   en el grupo                            layer = ephemeral
#   sondea currentSpend del presupuesto    describe_budget + aviso por SNS
#
# El mismo código (services/cloud_sweeper, SWEEPER__CLOUD=aws) y la misma regla que en Azure; el
# adaptador (cloud_sweeper/aws.py) lista con la Resource Groups Tagging API y borra con la API de
# cada servicio. El paquete se construye desde la rama (uv run python
# services/cloud_sweeper/build_lambda.py), no es una imagen común de GHCR.
#
# Coste en reposo ~0 €: 720 ejecuciones al mes de pocos segundos con 256 MB caben en la capa
# gratuita de Lambda (400.000 GB-s); Scheduler (14 M invocaciones) y SNS, también. Es capa base.

locals {
  sweeper              = var.sweeper_enabled ? 1 : 0
  sweeper_zip          = coalesce(var.sweeper_lambda_zip, "${path.module}/../../../services/cloud_sweeper/build/lambda.zip")
  sweeper_content_hash = "${trimsuffix(local.sweeper_zip, ".zip")}.content.sha256"
  # Lo que el adaptador sabe borrar (cloud_sweeper/aws.py, _DELETERS): la política IAM lo permite
  # solo sobre recursos con layer = ephemeral. Un tipo nuevo se añade en los dos sitios.
  sweeper_delete_actions = [
    "rds:DeleteDBCluster",
    "rds:DeleteDBInstance",
    "kafka:DeleteCluster",
    "ecs:DeleteService",
    "ecs:DeleteCluster",
    "eks:DeleteNodegroup",
    "eks:DeleteCluster",
    "elasticloadbalancing:DeleteLoadBalancer",
    "ec2:DeleteNatGateway",
    "ec2:ReleaseAddress",
    "bedrock-agentcore:DeleteAgentRuntime",
  ]
}

resource "aws_cloudwatch_log_group" "sweeper" {
  count             = local.sweeper
  name              = "/aws/lambda/${local.name}-sweeper"
  retention_in_days = 14
}

resource "aws_iam_role" "sweeper" {
  count = local.sweeper
  name  = "${local.name}-sweeper"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "sweeper" {
  count = local.sweeper
  name  = "barrido"
  role  = aws_iam_role.sweeper[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "Log"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.sweeper[0].arn}:*"
      },
      {
        # GetResources no admite recursos concretos: lee las etiquetas de toda la región.
        Sid      = "Inventario"
        Effect   = "Allow"
        Action   = "tag:GetResources"
        Resource = "*"
      },
      {
        Sid      = "Presupuesto"
        Effect   = "Allow"
        Action   = "budgets:ViewBudget"
        Resource = "arn:aws:budgets::${data.aws_caller_identity.current.account_id}:budget/${aws_budgets_budget.this["monthly"].name}"
      },
      {
        # La defensa en profundidad: aunque el código se equivoque, IAM no deja borrar nada que no
        # esté etiquetado como efímero (la capa base y lo creado a mano quedan fuera).
        Sid      = "BorrarSoloLoEfimero"
        Effect   = "Allow"
        Action   = local.sweeper_delete_actions
        Resource = "*"
        Condition = {
          StringEquals = { "aws:ResourceTag/layer" = "ephemeral" }
        }
      },
    ]
  })
}

resource "aws_lambda_function" "sweeper" {
  count         = local.sweeper
  function_name = "${local.name}-sweeper"
  description   = "Red de seguridad de costes (fase 13.3): borra la capa efímera caducada o por presupuesto."
  role          = aws_iam_role.sweeper[0].arn
  runtime       = "python3.12"
  architectures = ["arm64"] # Graviton: ~20 % más barato por GB-s; el paquete es Python puro
  handler       = "cloud_sweeper.aws.handler"
  filename      = local.sweeper_zip
  # Huella del contenido y no del zip (build_lambda.py): los bytes comprimidos cambian con la zlib
  # de quien construye, y la Lambda se volvería a subir en cada plan de la CI. Sin el zip
  # (terraform test) no hay huella; el apply exige haberlo construido.
  source_code_hash = fileexists(local.sweeper_content_hash) ? trimspace(file(local.sweeper_content_hash)) : null
  memory_size      = 256
  # Hasta 3 pasadas de borrado con 60 s entre ellas (sweep.py) más las llamadas a las APIs.
  timeout = 300

  environment {
    variables = {
      SWEEPER__CLOUD           = "aws"
      SWEEPER__AWS_BUDGET_NAME = aws_budgets_budget.this["monthly"].name
      SWEEPER__AWS_PROJECT     = var.project
      SWEEPER__AWS_ENVIRONMENT = var.environment
      SWEEPER__KILL_RATIO      = tostring(var.sweeper_budget_kill_ratio)
      SWEEPER__APPLY           = tostring(var.sweeper_apply)
    }
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.sweeper[0].name
  }
}

# ---------- Disparador horario: EventBridge Scheduler ----------

resource "aws_iam_role" "sweeper_scheduler" {
  count = local.sweeper
  name  = "${local.name}-sweeper-scheduler"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "scheduler.amazonaws.com" }
      Condition = { StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id } }
    }]
  })
}

resource "aws_iam_role_policy" "sweeper_scheduler" {
  count = local.sweeper
  name  = "invocar-barrido"
  role  = aws_iam_role.sweeper_scheduler[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "lambda:InvokeFunction"
      Resource = aws_lambda_function.sweeper[0].arn
    }]
  })
}

resource "aws_scheduler_schedule" "sweeper" {
  count               = local.sweeper
  name                = "${local.name}-sweeper"
  description         = "Barrido de la capa efímera (fase 13.3)."
  schedule_expression = var.sweeper_schedule

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.sweeper[0].arn
    role_arn = aws_iam_role.sweeper_scheduler[0].arn

    # Un fallo no se reintenta: la próxima hora vuelve a pasar.
    retry_policy {
      maximum_retry_attempts = 0
    }
  }
}

# ---------- Disparador por presupuesto: aviso real del monthly por SNS ----------
# Equivale a la "acción del presupuesto": Budgets publica cuando el gasto cruza un umbral y la
# Lambda barre en ese momento. El mensaje solo despierta al barrido; el gasto lo vuelve a leer
# (describe_budget), igual que en la pasada horaria.

resource "aws_sns_topic" "sweeper_budget" {
  count = local.sweeper
  name  = "${local.name}-sweeper-budget"
}

resource "aws_sns_topic_policy" "sweeper_budget" {
  count = local.sweeper
  arn   = aws_sns_topic.sweeper_budget[0].arn

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AvisosDelPresupuesto"
      Effect    = "Allow"
      Action    = "sns:Publish"
      Principal = { Service = "budgets.amazonaws.com" }
      Resource  = aws_sns_topic.sweeper_budget[0].arn
      Condition = { StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id } }
    }]
  })
}

resource "aws_lambda_permission" "sweeper_budget" {
  count         = local.sweeper
  statement_id  = "AvisoDelPresupuesto"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.sweeper[0].function_name
  principal     = "sns.amazonaws.com"
  source_arn    = aws_sns_topic.sweeper_budget[0].arn
}

resource "aws_sns_topic_subscription" "sweeper_budget" {
  count     = local.sweeper
  topic_arn = aws_sns_topic.sweeper_budget[0].arn
  protocol  = "lambda"
  endpoint  = aws_lambda_function.sweeper[0].arn
}
