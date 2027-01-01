# Fase 13.7, segunda parte: plan simulado (sin credenciales, sin red, sin coste) de ticketing_api, los
# servidores MCP, su gateway y los especialistas A2A: quién entra desde fuera, qué identidad exige cada
# uno y qué puede pedir cada rol.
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

run "agents_disabled_by_default" {
  command = plan

  variables {
    agents_enabled            = false
    outbound_identity_enabled = false
  }

  assert {
    condition = (
      toset(keys(aws_ecs_service.services)) == toset(["edge", "retrieval"])
      && length(aws_service_discovery_private_dns_namespace.agents) == 0
      && length(aws_iam_role.orchestrator) == 0
      && length(aws_iam_outbound_web_identity_federation.this) == 0
    )
    error_message = "Sin agents_enabled solo existe la primera parte."
  }

  assert {
    condition     = alltrue([for rule in aws_security_group.services_tasks[0].egress : rule.to_port == 443])
    error_message = "La primera parte solo sale por HTTPS."
  }
}

run "only_the_gateway_and_the_agents_are_reachable_from_outside" {
  command = plan

  assert {
    condition     = length(aws_ecs_service.services) == 10 && aws_ecs_service.services["edge"].desired_count == 2
    error_message = "Diez servicios; edge, con dos tareas."
  }

  assert {
    condition = (
      toset(keys(aws_lb_listener.services)) == toset(["edge", "retrieval", "mcp-gateway", "agent-refunds", "agent-creative", "agent-knowledge"])
      && toset(keys(aws_service_discovery_service.agents)) == toset(["ticketing-api", "mcp-catalog", "mcp-ticketing", "mcp-refunds"])
    )
    error_message = "ticketing_api no autentica y los servidores MCP solo esperan al gateway: sin balanceador."
  }

  assert {
    condition     = alltrue([for rule in aws_security_group.services_alb[0].ingress : rule.cidr_blocks == tolist(["203.0.113.7/32"])])
    error_message = "El balanceador solo debe aceptar la IP de quien prueba."
  }

  assert {
    condition     = alltrue([for rule in aws_security_group.services_tasks[0].ingress : length(coalesce(rule.cidr_blocks, [])) == 0])
    error_message = "A las tareas no se llega por IP: solo desde el balanceador o desde otra tarea."
  }

  assert {
    condition = alltrue([
      for name in keys(aws_service_discovery_service.agents) :
      can(jsondecode(aws_ecs_task_definition.services[name].container_definitions)[0].healthCheck.command)
    ])
    error_message = "Sin balanceador, ECS necesita el healthCheck del contenedor para publicarlo en el DNS."
  }

  assert {
    condition     = alltrue([for service in aws_ecs_service.services : service.tags.layer == "ephemeral" && service.tags.expires_on == "2027-01-01T20:00:00Z"])
    error_message = "Todo lo que cobra por hora debe caducar."
  }
}

run "tokens_are_accepted_only_from_the_expected_role" {
  command = plan

  assert {
    condition = alltrue([
      for server in ["catalog", "ticketing", "refunds"] : alltrue([
        for name, value in {
          MCP__AUTH              = "jwt"
          MCP__ISSUER            = "https://11111111-aaaa-bbbb-cccc-222222222222.tokens.sts.global.api.aws"
          MCP__JWKS_URI          = "https://11111111-aaaa-bbbb-cccc-222222222222.tokens.sts.global.api.aws/.well-known/jwks.json"
          MCP__GATEWAY_ROLE_ARN  = aws_iam_role.services_task["mcp-gateway"].arn
          MCP__CUSTOMER_CLAIM    = "customer_id"
          FASTMCP_STATELESS_HTTP = "true"
        } : contains(jsondecode(aws_ecs_task_definition.services["mcp-${server}"].container_definitions)[0].environment, { name = name, value = value })
      ])
    ])
    error_message = "Cada servidor MCP exige el JWT de STS del rol del gateway."
  }

  assert {
    condition = alltrue([
      for agent in ["refunds", "creative", "knowledge"] : alltrue([
        for name, value in {
          A2A__IDENTITY                        = "aws"
          A2A__ALLOWED_CALLERS                 = jsonencode([aws_iam_role.orchestrator[0].arn])
          TICKETING_API__BASE_URL              = "http://ticketing-api.genaipocs-dev.internal:8000"
          POSTGRES__USER                       = "agent_${agent}"
          OTEL_INSTRUMENTATION_A2A_SDK_ENABLED = "false"
        } : contains(jsondecode(aws_ecs_task_definition.services["agent-${agent}"].container_definitions)[0].environment, { name = name, value = value })
      ])
    ])
    error_message = "Los agentes solo atienden al orquestador y nunca se llaman a sí mismos por falta de TICKETING_API__BASE_URL."
  }

  assert {
    condition = alltrue([
      for name, value in {
        MCP__EXCHANGER                    = "aws"
        MCP__GATEWAY_AUTH__AUDIENCE       = "cliente-de-prueba"
        MCP__GATEWAY_AUTH__CUSTOMER_CLAIM = "custom:customer_id"
      } : contains(jsondecode(aws_ecs_task_definition.services["mcp-gateway"].container_definitions)[0].environment, { name = name, value = value })
    ])
    error_message = "El gateway valida el ID token de Cognito y pide a STS uno nuevo por servidor."
  }

  assert {
    condition     = !contains(aws_cognito_user_pool_client.mcp[0].write_attributes, "custom:customer_id")
    error_message = "Un usuario no puede elegir de qué cliente es."
  }
}

run "each_role_can_only_do_its_job" {
  command = plan

  assert {
    condition = (
      jsondecode(aws_iam_role_policy.agent_services["mcp-gateway"].policy).Statement[0].Condition["ForAllValues:StringEquals"]["sts:IdentityTokenAudience"]
      == ["api://genaipocs-mcp/catalog", "api://genaipocs-mcp/refunds", "api://genaipocs-mcp/ticketing"]
      && jsondecode(aws_iam_role_policy.orchestrator[0].policy).Statement[0].Condition["ForAllValues:StringEquals"]["sts:IdentityTokenAudience"]
      == ["api://genaipocs-agents/creative", "api://genaipocs-agents/knowledge", "api://genaipocs-agents/refunds"]
    )
    error_message = "Cada rol solo pide tokens para sus destinos."
  }

  assert {
    condition = alltrue([
      for policy in [aws_iam_role_policy.agent_services["mcp-gateway"].policy, aws_iam_role_policy.orchestrator[0].policy] :
      jsondecode(policy).Statement[0].Condition.NumericLessThanEquals["sts:DurationSeconds"] == "300"
      && jsondecode(policy).Statement[0].Condition.Null["sts:IdentityTokenAudience"] == "false"
    ])
    error_message = "Tokens de 5 minutos como mucho y siempre con audience."
  }

  assert {
    condition = (
      jsondecode(aws_iam_role_policy.agent_services["mcp-gateway"].policy).Statement[1].Condition
      == { Null = { "aws:TagKeys" = "false" }, "ForAllValues:StringEquals" = { "aws:TagKeys" = ["customer_id", "scope"] } }
      && !strcontains(aws_iam_role_policy.orchestrator[0].policy, "TagGetWebIdentityToken")
    )
    error_message = "El gateway solo firma cliente y scope; el orquestador, ninguna etiqueta."
  }

  assert {
    condition = alltrue([
      for name, policy in aws_iam_role_policy.agent_services : name == "mcp-gateway" || !strcontains(policy.policy, "WebIdentityToken")
    ])
    error_message = "Nadie más puede pedir tokens de identidad."
  }

  assert {
    condition = alltrue([
      for name, user in { ticketing-api = "ticketing_api", agent-refunds = "agent_refunds", agent-creative = "agent_creative", agent-knowledge = "agent_knowledge" } :
      endswith([for s in jsondecode(aws_iam_role_policy.agent_services[name].policy).Statement : s.Resource if s.Sid == "Aurora"][0], "dbuser:cluster-EXPRESS/${user}")
    ])
    error_message = "Cada servicio entra en Aurora solo con su usuario."
  }

  assert {
    condition     = toset(keys(aws_iam_role_policy.services_retrieval)) == toset(["edge", "retrieval", "agent-refunds", "agent-knowledge"])
    error_message = "El Creativo, ticketing_api y los MCP no leen el índice."
  }

  assert {
    condition = alltrue([
      for name in ["mcp-catalog", "mcp-ticketing", "mcp-refunds"] : !contains(keys(aws_iam_role_policy.agent_services), name)
    ])
    error_message = "Los servidores MCP no necesitan ningún permiso de AWS."
  }
}

run "agents_need_the_outbound_identity" {
  command = plan

  variables {
    outbound_identity_enabled = false
  }

  expect_failures = [terraform_data.agents_requirements]
}
