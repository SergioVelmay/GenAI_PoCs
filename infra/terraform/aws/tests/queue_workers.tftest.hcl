# Fase 13.7, tercera parte: plan simulado (sin credenciales, sin red, sin coste) de los casos por colas:
# quién lee y quién publica en cada cola, con qué identidad se llama a los especialistas y cuándo escala.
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

  mock_data "aws_vpc" {
    defaults = {
      id         = "vpc-0123456789abcdef0"
      cidr_block = "172.31.0.0/16"
    }
  }

  mock_data "aws_subnets" {
    defaults = {
      ids = ["subnet-a", "subnet-b", "subnet-c"]
    }
  }

  mock_data "aws_subnet" {
    defaults = {
      cidr_block = "172.31.0.0/20"
    }
  }

  mock_resource "aws_cognito_user_pool" {
    override_during = plan
    defaults = {
      id = "eu-north-1_Prueba"
    }
  }

  mock_resource "aws_cognito_user_pool_client" {
    override_during = plan
    defaults = {
      id = "cliente-de-prueba"
    }
  }

  mock_resource "aws_iam_role" {
    override_during = plan
    defaults = {
      arn = "arn:aws:iam::000000000000:role/genaipocs-test"
    }
  }

  mock_resource "aws_security_group" {
    override_during = plan
    defaults = {
      id = "sg-0123456789abcdef0"
    }
  }

  mock_resource "aws_cloudformation_stack" {
    override_during = plan
    defaults = {
      outputs = {
        Host       = "genaipocs-dev-vector-db.cluster-y.eu-north-1.rds.amazonaws.com"
        Port       = "5432"
        ResourceId = "cluster-EXPRESS"
      }
    }
  }

  mock_resource "aws_lb" {
    override_during = plan
    defaults = {
      arn      = "arn:aws:elasticloadbalancing:eu-north-1:000000000000:loadbalancer/app/genaipocs-test/0123456789abcdef"
      dns_name = "genaipocs-test.eu-north-1.elb.amazonaws.com"
    }
  }

  mock_resource "aws_iam_outbound_web_identity_federation" {
    override_during = plan
    defaults = {
      issuer_identifier = "https://11111111-aaaa-bbbb-cccc-222222222222.tokens.sts.global.api.aws"
    }
  }
}

variables {
  budget_email              = "alertas@genaipocs.example"
  services_enabled          = true
  agents_enabled            = true
  queue_workers_enabled     = true
  vector_db_enabled         = true
  vector_db_express         = true
  outbound_identity_enabled = true
  services_client_cidr      = "203.0.113.7/32"
  ephemeral_expires_on      = "2027-01-01T20:00:00Z"
  edge_image                = "ghcr.io/sergiovelmay/genaipocs-edge-api@sha256:0000000000000000000000000000000000000000000000000000000000000000"
  retrieval_image           = "ghcr.io/sergiovelmay/genaipocs-retrieval@sha256:1111111111111111111111111111111111111111111111111111111111111111"
  ticketing_image           = "ghcr.io/sergiovelmay/genaipocs-ticketing-api@sha256:2222222222222222222222222222222222222222222222222222222222222222"
  mcp_image                 = "ghcr.io/sergiovelmay/genaipocs-mcp-servers@sha256:3333333333333333333333333333333333333333333333333333333333333333"
  agents_image              = "ghcr.io/sergiovelmay/genaipocs-agents@sha256:4444444444444444444444444444444444444444444444444444444444444444"
}

run "workers_disabled_by_default" {
  command = plan

  variables {
    queue_workers_enabled = false
  }

  assert {
    condition = (
      length(aws_ecs_service.workers) == 0 && length(aws_sqs_queue.cases) == 0
      && length(aws_appautoscaling_target.workers) == 0 && length(aws_cloudwatch_metric_alarm.workers_waiting) == 0
    )
    error_message = "Sin queue_workers_enabled no hay colas, workers ni alarmas."
  }

  assert {
    condition     = contains(jsondecode(aws_ecs_task_definition.services["edge"].container_definitions)[0].environment, { name = "EDGE__CASES_BACKEND", value = "disabled" })
    error_message = "Sin workers nadie atendería los casos: edge no debe aceptarlos."
  }
}

run "every_queue_has_a_dead_letter_queue_and_its_logical_name" {
  command = plan

  assert {
    condition = (
      toset(keys(aws_sqs_queue.cases)) == toset(["support-emails", "case-triaged-refunds", "case-triaged-creative", "case-triaged-knowledge", "case-outcomes"])
      && toset(keys(aws_sqs_queue.cases)) == toset(keys(aws_sqs_queue.cases_dlq))
      && alltrue([for name, queue in aws_sqs_queue.cases : queue.name == name && aws_sqs_queue.cases_dlq[name].name == "${name}-dlq"])
    )
    error_message = "El adaptador busca las colas por el nombre del topic, sin prefijo, y exige DLQ."
  }

  assert {
    # El especialista tiene 120 s (A2A__TIMEOUT_S): el mensaje no puede reaparecer antes.
    condition     = alltrue([for queue in aws_sqs_queue.cases : queue.visibility_timeout_seconds > 120])
    error_message = "Con menos visibilidad, otro worker cogería un caso que aún está en marcha."
  }
}

run "the_human_review_keeps_its_own_outcomes_queue" {
  command = plan

  variables {
    case_review_enabled = true
  }

  assert {
    condition     = !contains(keys(aws_sqs_queue.cases), "case-outcomes") && aws_sqs_queue.case_review["outcomes"].name == "case-outcomes"
    error_message = "Con la espera humana activa, case-outcomes la crea case_review.tf: dos no caben."
  }
}

run "the_relay_is_always_on_and_the_others_start_at_zero" {
  command = plan

  assert {
    condition     = { for name, service in aws_ecs_service.workers : name => service.desired_count } == { worker-cases = 0, worker-relay = 1, worker-triage = 0 }
    error_message = "Sin un relay encendido, nadie publica el primer caso que da de alta edge."
  }

  assert {
    condition = (
      toset(keys(aws_appautoscaling_target.workers)) == toset(["worker-triage", "worker-cases"])
      && alltrue([for target in aws_appautoscaling_target.workers : target.min_capacity == 0 && target.max_capacity == 2])
    )
    error_message = "Escalan el triaje y los casos, de 0 a 2."
  }

  assert {
    condition     = alltrue([for service in aws_ecs_service.workers : service.tags.layer == "ephemeral" && service.tags.expires_on == "2027-01-01T20:00:00Z"])
    error_message = "Todo lo que cobra por hora debe caducar."
  }
}

run "it_scales_out_on_waiting_cases_and_in_only_when_nothing_is_running" {
  command = plan

  assert {
    condition = (
      toset(keys(aws_cloudwatch_metric_alarm.workers_waiting)) == toset(["support-emails", "case-triaged-creative", "case-triaged-knowledge", "case-triaged-refunds"])
      && alltrue([for queue, alarm in aws_cloudwatch_metric_alarm.workers_waiting : alarm.dimensions.QueueName == queue && alarm.metric_name == "ApproximateNumberOfMessagesVisible" && alarm.threshold == 1])
    )
    error_message = "Una alarma por cola: una cola dormida no publica métricas y no debe tapar a las demás."
  }

  assert {
    condition = (
      toset(flatten([for query in aws_cloudwatch_metric_alarm.workers_idle["worker-triage"].metric_query : [for metric in query.metric : metric.metric_name]]))
      == toset(["ApproximateNumberOfMessagesVisible", "ApproximateNumberOfMessagesNotVisible"])
      && aws_cloudwatch_metric_alarm.workers_idle["worker-triage"].evaluation_periods == 3
      && aws_cloudwatch_metric_alarm.workers_idle["worker-triage"].threshold == 0
    )
    error_message = "Bajar a cero contando solo los visibles cortaría un caso en marcha."
  }

  assert {
    condition = (
      length(flatten([for query in aws_cloudwatch_metric_alarm.workers_idle["worker-cases"].metric_query : query.metric])) == 8
      && alltrue([for alarm in merge(aws_cloudwatch_metric_alarm.workers_waiting, aws_cloudwatch_metric_alarm.workers_idle) : alarm.treat_missing_data == "notBreaching"])
    )
    error_message = "worker-cases mira visibles y en curso de sus tres colas y de support-emails; sin datos, ni sube ni baja."
  }

  # Las dos políticas no se conocen hasta el apply: se comprueba quién despierta a quién en el local.
  assert {
    condition = (
      contains(local.worker_wakes["worker-cases"], "support-emails")
      && local.worker_wakes["worker-triage"] == tolist(["support-emails"])
    )
    error_message = "Un email despierta a los dos workers: esperar a la segunda cola suma otros 4 minutos."
  }

  assert {
    condition = alltrue([
      for name in ["worker-triage", "worker-cases"] :
      aws_appautoscaling_policy.workers_out[name].step_scaling_policy_configuration[0].adjustment_type == "ChangeInCapacity"
      && aws_appautoscaling_policy.workers_in[name].step_scaling_policy_configuration[0].adjustment_type == "ExactCapacity"
    ])
    error_message = "Sube de una en una y baja directamente a cero."
  }
}

run "the_workers_run_the_consumer_and_listen_to_nobody" {
  command = plan

  assert {
    condition = alltrue([
      for name, command in { worker-triage = ["triage"], worker-cases = ["refunds", "creative", "knowledge"], worker-relay = ["relay"] } :
      jsondecode(aws_ecs_task_definition.services[name].container_definitions)[0].entryPoint == ["python", "-m", "orchestrator.worker"]
      && jsondecode(aws_ecs_task_definition.services[name].container_definitions)[0].command == command
      && length(jsondecode(aws_ecs_task_definition.services[name].container_definitions)[0].portMappings) == 0
      && !can(jsondecode(aws_ecs_task_definition.services[name].container_definitions)[0].healthCheck)
      && contains(jsondecode(aws_ecs_task_definition.services[name].container_definitions)[0].environment, { name = "ORCHESTRATOR__BROKER", value = "sqs" })
    ])
    error_message = "Los workers arrancan el consumidor de colas, sin puertos ni comprobación por HTTP."
  }

  assert {
    condition = (
      toset(keys(aws_lb_listener.services)) == toset(["edge", "retrieval", "mcp-gateway"])
      && length([for name in keys(aws_service_discovery_service.agents) : name if startswith(name, "agent-")]) == 3
    )
    error_message = "Con los workers, los especialistas solo responden dentro."
  }

  assert {
    # El cliente A2A llama a la URL que anuncia la Agent Card: tiene que ser la interna.
    condition = alltrue([
      for agent in ["refunds", "creative", "knowledge"] :
      jsondecode(aws_ecs_task_definition.services["agent-${agent}"].container_definitions)[0].command == [agent, "--public-url", "http://agent-${agent}.genaipocs-dev.internal:8000"]
    ])
    error_message = "El balanceador no acepta a los workers."
  }
}

run "each_worker_only_touches_its_queues" {
  command = plan

  assert {
    condition = (
      jsondecode(aws_iam_role_policy.agent_services["worker-triage"].policy).Statement[2].Resource == ["arn:aws:sqs:eu-north-1:000000000000:support-emails"]
      && length([for s in jsondecode(aws_iam_role_policy.agent_services["worker-cases"].policy).Statement : s if s.Sid == "Consume"][0].Resource) == 3
      && !strcontains(aws_iam_role_policy.agent_services["worker-cases"].policy, "support-emails")
      && !strcontains(aws_iam_role_policy.agent_services["worker-cases"].policy, "bedrock:")
    )
    error_message = "El triaje lee los emails; worker-cases, los casos triados, y no llama al modelo."
  }

  assert {
    condition = (
      [for s in jsondecode(aws_iam_role_policy.agent_services["worker-relay"].policy).Statement : s.Sid] == ["Aurora", "Publish"]
      && !strcontains(aws_iam_role_policy.agent_services["worker-relay"].policy, "ReceiveMessage")
      && !strcontains(aws_iam_role_policy.agent_services["edge"].policy, "sqs:")
    )
    error_message = "Solo el relay publica, y no lee ninguna cola; edge ni las toca."
  }

  assert {
    condition = alltrue(flatten([
      for name in ["worker-triage", "worker-cases"] : [
        for s in jsondecode(aws_iam_role_policy.agent_services[name].policy).Statement :
        alltrue([for arn in s.Resource : endswith(arn, "-dlq")]) if try(contains(s.Action, "sqs:SendMessage"), false)
      ]
    ]))
    error_message = "Un worker solo escribe en sus DLQ: los eventos salen por el outbox."
  }

  assert {
    condition = (
      !contains(keys(aws_iam_role.services_task), "worker-cases")
      && aws_iam_role_policy.agent_services["worker-cases"].role == aws_iam_role.orchestrator[0].name
      && length(data.aws_iam_policy_document.orchestrator_trust[0].statement) == 1
    )
    error_message = "worker-cases es el orquestador, y nadie más puede asumir su rol."
  }

  assert {
    condition = alltrue([
      for name, user in { edge = "edge", worker-triage = "worker_triage", worker-cases = "worker_cases", worker-relay = "worker_relay" } :
      contains(jsondecode(aws_ecs_task_definition.services[name].container_definitions)[0].environment, { name = "POSTGRES__USER", value = user })
      && endswith([for s in jsondecode(aws_iam_role_policy.agent_services[name].policy).Statement : s.Resource if s.Sid == "Aurora"][0], "/${user}")
    ])
    error_message = "Cada uno entra en Aurora solo con su usuario."
  }
}

run "a_case_belongs_to_the_customer_signed_by_cognito" {
  command = plan

  assert {
    condition = alltrue([
      for name, value in { EDGE__CASES_BACKEND = "postgres", EDGE__CUSTOMER_CLAIM = "custom:customer_id" } :
      contains(jsondecode(aws_ecs_task_definition.services["edge"].container_definitions)[0].environment, { name = name, value = value })
    ])
    error_message = "El `sub` de Cognito no es el cliente de Genaipocs."
  }

  assert {
    condition = (
      contains(aws_cognito_user_pool_client.services[0].read_attributes, "custom:customer_id")
      && !contains(aws_cognito_user_pool_client.services[0].write_attributes, "custom:customer_id")
    )
    error_message = "El usuario lee su cliente, pero no lo elige."
  }
}

run "the_bedrock_quota_is_shared_between_tasks" {
  command = plan

  assert {
    condition     = contains(jsondecode(aws_ecs_task_definition.services["worker-triage"].container_definitions)[0].environment, { name = "LLM_GATEWAY__REQUESTS_PER_MINUTE", value = "10" })
    error_message = "20 peticiones por minuto de la cuenta entre 2 tareas."
  }
}

run "workers_need_the_agents" {
  command = plan

  variables {
    agents_enabled = false
  }

  expect_failures = [terraform_data.queue_workers_requirements]
}
