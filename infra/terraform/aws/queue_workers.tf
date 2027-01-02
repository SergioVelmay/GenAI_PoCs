# Fase 13.7, tercera parte: los casos de la web, de punta a punta por colas SQS. Desactivado por defecto
# (queue_workers_enabled; exige agents_enabled). Sustituye a los workers de la 10.6, que tenían clúster
# propio, un solo rol y una imagen en ECR.
#
#   edge ──caso + evento (una transacción)──▶ Aurora ◀──outbox── worker-relay ──▶ colas SQS
#   support-emails ──▶ worker-triage (Bedrock) ──outbox──▶ case-triaged-{refunds,creative,knowledge}
#   case-triaged-* ──▶ worker-cases ──A2A con JWT de STS──▶ agent-{refunds,creative,knowledge}
#
#   Azure (14 B.6b)                    AWS (13.7)                            GCP (15)
#   Container Apps + KEDA              ECS + Application Auto Scaling        Worker pool + CREMA
#   Regla azure-servicebus             Alarmas de CloudWatch sobre SQS       Backlog de Pub/Sub
#
# - **El relay va aparte y siempre encendido.** edge también escribe en el outbox: si el relay viviera en
#   los workers, con ellos a cero nadie publicaría el primer caso ni habría nada que los despertara.
# - **Escalado por pasos, de 0 a queue_worker_max_tasks.** Sube de una en una si hay mensajes que nadie ha
#   cogido (un email despierta también a worker-cases, que así está listo al acabar el triaje) y baja a cero cuando no quedan ni en espera ni en curso durante 3 minutos: nunca corta un caso
#   a medias. AWS recomienda *target tracking* con mensajes por tarea; con un techo de 2 no aporta, tarda
#   15 minutos en bajar y puede quitar una tarea ocupada. Su métrica RunningTaskCount pide Container
#   Insights, que aquí está apagado.
# - **Mínimo privilegio:** cada worker lee solo sus colas y solo el relay publica en ellas. En Aurora,
#   cada uno entra con su usuario (scripts/grant_aurora_iam_users.py).
# - **Los especialistas pasan a ser internos:** ya no los llama quien prueba, sino worker-cases.
# - **Coste** (API de precios, 02-01-2027, 0,91 €/$): el relay, 0,016 €/h con su IPv4 (0,39 € al día); los
#   otros dos, lo mismo por tarea mientras hay casos. Como sondea el outbox, Aurora no se pausa: otros
#   ~1,5 € al día con 0,5 ACU. Las alarmas usan 14 métricas, 10 gratis. SQS: un millón de peticiones
#   gratis al mes.

locals {
  queue_workers_on = local.agents_on && var.queue_workers_enabled
  queue_workers    = local.queue_workers_on ? 1 : 0
  # La VPC por defecto la usan el clúster MSK del log (3.P7), Aurora y los servicios (13.7).
  default_vpc = var.event_log_enabled || var.vector_db_enabled || var.services_enabled ? 1 : 0

  worker_commands = {
    worker-triage = ["triage"]
    worker-cases  = ["refunds", "creative", "knowledge"]
    worker-relay  = ["relay"]
  }
  worker_tasks = local.queue_workers_on ? { for name, command in local.worker_commands :
    name => merge(local.small_service, { image = var.agents_image, command = command })
  } : {}

  # Cola (nombre lógico del topic: sqs.queue_name cambia los puntos por guiones) y quién la lee.
  # case-outcomes no la lee nadie aquí: la consume la espera humana (case_review.tf), que la crea si
  # está activa.
  case_queues = merge(
    { support-emails = "worker-triage" },
    { for agent in keys(local.a2a_agents) : "case-triaged-${agent}" => "worker-cases" },
    { case-outcomes = "" },
  )
  case_queues_created = { for queue, reader in local.case_queues : queue => reader if local.queue_workers_on && !(queue == "case-outcomes" && var.case_review_enabled) }
  sqs_arn_prefix      = "arn:aws:sqs:${var.region}:${data.aws_caller_identity.current.account_id}"

  # Los que escalan con sus colas. El relay no: siempre hay uno.
  scaled_workers = { for name in distinct(compact(values(local.case_queues))) :
    name => sort([for queue, reader in local.case_queues : queue if reader == name]) if local.queue_workers_on
  }

  # Un email despierta a los dos: las métricas de SQS llegan con 2-4 minutos de retraso, y esperar a la
  # segunda cola para arrancar worker-cases sumaba otra espera igual (medido: 7 min 39 s por caso).
  worker_wakes = { for name, queues in local.scaled_workers :
    name => distinct(concat(["support-emails"], queues))
  }

  worker_common_env = {
    ORCHESTRATOR__BROKER   = "sqs"
    ORCHESTRATOR__PREFETCH = "2"
    SQS__REGION            = var.region
  }
  model_env = {
    LLM_PROVIDER                 = "aws"
    BEDROCK__CHAT_MODEL_ID       = var.agents_chat_model_id
    BEDROCK__CHEAP_CHAT_MODEL_ID = var.agents_cheap_model_id
    BEDROCK__REGION              = var.region
  }
  # Los casos no tienen a nadie esperando en la web: mejor esperar cuota que fallar y repetir el caso.
  # Cada tarea limita su ritmo, porque la cuota de Bedrock es de toda la cuenta.
  patient_llm_env = {
    LLM_GATEWAY__REQUESTS_PER_MINUTE = tostring(max(1, floor(var.bedrock_requests_per_minute / max(1, var.queue_worker_max_tasks))))
    LLM_GATEWAY__MAX_QUEUE_SECONDS   = "60"
  }

  worker_env = local.queue_workers_on ? {
    worker-triage = merge(local.worker_common_env, local.model_env, local.patient_llm_env, local.postgres_env["worker-triage"])
    # El modelo lo llama cada especialista en su contenedor; aquí solo se construye el cliente.
    worker-cases = merge(local.worker_common_env, local.model_env, local.postgres_env["worker-cases"], {
      ORCHESTRATOR__SPECIALISTS            = "a2a"
      A2A__IDENTITY                        = "aws"
      A2A__URLS                            = jsonencode({ for agent in keys(local.a2a_agents) : agent => "http://agent-${agent}.${local.internal_domain}:8000" })
      STS__REGION                          = var.region
      OTEL_INSTRUMENTATION_A2A_SDK_ENABLED = "false"
    })
    worker-relay = merge(local.worker_common_env, local.postgres_env["worker-relay"])
  } : {}

  # Leer una cola es también apartar en su DLQ lo irrecuperable (lo hace el adaptador).
  worker_queue_statements = merge(
    { for name in distinct(compact(values(local.case_queues))) : name => [
      {
        Sid      = "Consume"
        Effect   = "Allow"
        Action   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:ChangeMessageVisibility", "sqs:GetQueueAttributes", "sqs:GetQueueUrl"]
        Resource = [for queue, reader in local.case_queues : "${local.sqs_arn_prefix}:${queue}" if reader == name]
      },
      {
        Sid      = "DeadLetter"
        Effect   = "Allow"
        Action   = ["sqs:SendMessage", "sqs:GetQueueUrl"]
        Resource = [for queue, reader in local.case_queues : "${local.sqs_arn_prefix}:${queue}-dlq" if reader == name]
      }
    ] },
    { worker-relay = [
      {
        Sid      = "Publish"
        Effect   = "Allow"
        Action   = ["sqs:SendMessage", "sqs:GetQueueUrl"]
        Resource = [for queue in keys(local.case_queues) : "${local.sqs_arn_prefix}:${queue}"]
      }
    ] },
  )
}

resource "terraform_data" "queue_workers_requirements" {
  count = var.queue_workers_enabled ? 1 : 0

  lifecycle {
    precondition {
      condition     = var.services_enabled && var.agents_enabled
      error_message = "queue_workers_enabled exige services_enabled y agents_enabled: los casos entran por edge y los resuelven los agentes."
    }
  }
}

data "aws_vpc" "default" {
  count   = local.default_vpc
  default = true
}

data "aws_subnets" "default" {
  count = local.default_vpc
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default[0].id]
  }
}

data "aws_iam_policy_document" "ecs_tasks_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

# ---------- Colas ----------

resource "aws_sqs_queue" "cases_dlq" {
  for_each                  = local.case_queues_created
  name                      = "${each.key}-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

resource "aws_sqs_queue" "cases" {
  for_each = local.case_queues_created
  name     = each.key
  # Un caso tarda segundos; worker-cases espera al especialista 120 s como mucho (A2A__TIMEOUT_S).
  visibility_timeout_seconds = 300
  receive_wait_time_seconds  = 10
  # Un día: nadie lee case-outcomes sin la espera humana, y los casos son sintéticos.
  message_retention_seconds = 86400
  sqs_managed_sse_enabled   = true

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.cases_dlq[each.key].arn
    maxReceiveCount     = var.max_deliveries
  })
}

# ---------- Servicios ----------
# Aparte de aws_ecs_service.services: sin balanceador ni DNS (nadie los llama), y el número de tareas lo
# decide el escalado y no Terraform.

resource "aws_ecs_service" "workers" {
  for_each = local.worker_tasks

  name            = each.key
  cluster         = aws_ecs_cluster.services[0].id
  task_definition = aws_ecs_task_definition.services[each.key].arn
  launch_type     = "FARGATE"
  desired_count   = contains(keys(local.scaled_workers), each.key) ? 0 : 1
  tags            = local.ephemeral_tags
  propagate_tags  = "SERVICE"

  wait_for_steady_state = true

  network_configuration {
    subnets          = local.services_subnets
    security_groups  = [aws_security_group.services_tasks[0].id]
    assign_public_ip = true
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  lifecycle {
    ignore_changes = [desired_count]
  }

  timeouts {
    create = "10m"
    update = "10m"
    delete = "15m"
  }

  depends_on = [
    aws_sqs_queue.cases,
    aws_iam_role_policy.services_execution,
    aws_iam_role_policy.agent_services,
    aws_iam_role_policy.orchestrator,
    aws_iam_role_policy_attachment.services_collector,
  ]
}

# ---------- Escalado ----------

resource "aws_appautoscaling_target" "workers" {
  for_each           = local.scaled_workers
  service_namespace  = "ecs"
  resource_id        = "service/${aws_ecs_cluster.services[0].name}/${aws_ecs_service.workers[each.key].name}"
  scalable_dimension = "ecs:service:DesiredCount"
  min_capacity       = 0
  # Techo útil = la cuota del modelo (scripts/capacity_plan.py): más tareas solo dan 429.
  max_capacity = var.queue_worker_max_tasks
}

resource "aws_appautoscaling_policy" "workers_out" {
  for_each           = local.scaled_workers
  name               = "${each.key}-out"
  policy_type        = "StepScaling"
  service_namespace  = aws_appautoscaling_target.workers[each.key].service_namespace
  resource_id        = aws_appautoscaling_target.workers[each.key].resource_id
  scalable_dimension = aws_appautoscaling_target.workers[each.key].scalable_dimension

  step_scaling_policy_configuration {
    adjustment_type         = "ChangeInCapacity"
    metric_aggregation_type = "Maximum"
    # Lo que tarda en arrancar una tarea y en notarse en la métrica: sin esto, un solo caso pediría dos.
    cooldown = 120

    step_adjustment {
      metric_interval_lower_bound = 0
      scaling_adjustment          = 1
    }
  }
}

resource "aws_appautoscaling_policy" "workers_in" {
  for_each           = local.scaled_workers
  name               = "${each.key}-in"
  policy_type        = "StepScaling"
  service_namespace  = aws_appautoscaling_target.workers[each.key].service_namespace
  resource_id        = aws_appautoscaling_target.workers[each.key].resource_id
  scalable_dimension = aws_appautoscaling_target.workers[each.key].scalable_dimension

  step_scaling_policy_configuration {
    adjustment_type         = "ExactCapacity"
    metric_aggregation_type = "Maximum"
    cooldown                = 60

    step_adjustment {
      metric_interval_upper_bound = 0
      scaling_adjustment          = 0
    }
  }
}

# Una alarma por cola y sin sumar: una cola sin uso durante 6 horas deja de publicar métricas, y así no
# tapa a las demás. Al despertar, su primer dato puede tardar hasta 15 minutos.
resource "aws_cloudwatch_metric_alarm" "workers_waiting" {
  for_each            = { for queue, reader in local.case_queues : queue => reader if local.queue_workers_on && reader != "" }
  alarm_name          = "${local.name}-${each.key}-waiting"
  alarm_description   = "Hay casos que ninguna tarea ha cogido: una tarea más."
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateNumberOfMessagesVisible"
  dimensions          = { QueueName = each.key }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = 1
  treat_missing_data  = "notBreaching"
  alarm_actions       = [for name in sort(keys(local.worker_wakes)) : aws_appautoscaling_policy.workers_out[name].arn if contains(local.worker_wakes[name], each.key)]
}

# Suma las colas que lo despiertan: en una suma de CloudWatch, un dato que falta cuenta como 0. Con una tarea
# encendida todas publican, porque las consulta sin parar. Tres datos seguidos, porque los valores son
# aproximados. Si no hubiera ningún dato, no baja: mejor una tarea de más que un caso cortado.
resource "aws_cloudwatch_metric_alarm" "workers_idle" {
  for_each            = local.worker_wakes
  alarm_name          = "${local.name}-${each.key}-idle"
  alarm_description   = "Ni casos en espera ni en curso durante 3 minutos: a cero."
  comparison_operator = "LessThanOrEqualToThreshold"
  threshold           = 0
  evaluation_periods  = 3
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_appautoscaling_policy.workers_in[each.key].arn]

  metric_query {
    id          = "pending"
    label       = "Casos en espera o en curso"
    expression  = join(" + ", [for index, queue in each.value : "v${index} + n${index}"])
    return_data = true
  }

  dynamic "metric_query" {
    for_each = merge([for index, queue in each.value : {
      "v${index}" = { queue = queue, metric = "ApproximateNumberOfMessagesVisible" }
      "n${index}" = { queue = queue, metric = "ApproximateNumberOfMessagesNotVisible" }
    }]...)
    content {
      id = metric_query.key
      metric {
        namespace   = "AWS/SQS"
        metric_name = metric_query.value.metric
        dimensions  = { QueueName = metric_query.value.queue }
        period      = 60
        stat        = "Maximum"
      }
    }
  }
}
