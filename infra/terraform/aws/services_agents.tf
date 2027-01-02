# Fase 13.7, segunda parte: ticketing_api, los tres servidores MCP con su gateway y los tres
# especialistas A2A, en el mismo clúster que services.tf. Desactivado por defecto (agents_enabled).
#
#   usuario ──ID token de Cognito──▶ gateway MCP ──JWT de STS por servidor──▶ MCP ──▶ ticketing_api ──▶ Aurora
#   orquestador ──JWT de STS por especialista──▶ agentes ──▶ Bedrock, S3 Vectors, ticketing_api, Aurora
#
# - **Identidad sin claves:** STS firma cada token con el rol de la tarea (`GetWebIdentityToken`). El
#   emisor es de toda la cuenta, así que cada servicio exige el ARN exacto de quien llama y la
#   política de cada rol solo deja pedir tokens para sus destinos, de 5 minutos como mucho.
# - **Red:** los servidores MCP y ticketing_api son internos. Se llaman por un DNS privado (Cloud Map),
#   el equivalente de la entrada interna de Container Apps. El gateway y los agentes salen por el
#   balanceador, que solo responde a services_client_cidr, para poder medirlos desde fuera.
# - **Una tarea por servidor MCP y por el gateway:** el límite de llamadas vive en memoria.
#   FASTMCP_STATELESS_HTTP evita que un reinicio rompa la sesión del cliente.
# - **Base de datos:** Aurora exprés con IAM y un usuario por servicio (`rds-db:connect` solo para el
#   suyo). Los usuarios los crea `scripts/grant_aurora_iam_users.py` después del apply.
# - **Coste:** ~0,27 €/h con la primera parte (11 tareas contando las dos de edge, 13 IPv4 y el
#   balanceador), más Aurora: 0,13 € por ACU y hora, como mucho 2. STS e IAM no tienen precio en la
#   API de precios de AWS (01-01-2027).

locals {
  agents_on = var.services_enabled && var.agents_enabled

  mcp_servers       = { catalog = 8101, ticketing = 8102, refunds = 8103 }
  a2a_agents        = { refunds = 8201, creative = 8202, knowledge = 8203 } # Puerto en el balanceador.
  internal_domain   = "${local.name}.internal"
  ticketing_url     = "http://ticketing-api.${local.internal_domain}:8000"
  outbound_issuer   = try(aws_iam_outbound_web_identity_federation.this[0].issuer_identifier, "")
  cognito_issuer    = try("https://cognito-idp.${var.region}.amazonaws.com/${aws_cognito_user_pool.services[0].id}", "")
  services_base_url = try("http://${aws_lb.services[0].dns_name}", "")

  # Poca CPU y 1 GB, que es lo que pide el sidecar del collector además de la aplicación.
  small_service = merge(local.service_defaults, { cpu = 256 })

  agent_services = var.agents_enabled ? merge(
    {
      ticketing-api = merge(local.small_service, { image = var.ticketing_image })
      mcp-gateway   = merge(local.small_service, { image = var.mcp_image, port = 8100, listener_port = 8100, command = ["gateway"] })
    },
    { for server, port in local.mcp_servers : "mcp-${server}" => merge(local.small_service, { image = var.mcp_image, port = port, command = [server] }) },
    # Con los workers, los llama worker-cases por el DNS interno; sin ellos, quien prueba.
    { for agent, port in local.a2a_agents : "agent-${agent}" => merge(local.service_defaults, { image = var.agents_image, listener_port = var.queue_workers_enabled ? 0 : port }) },
  ) : {}
  # Aparte de agent_services: la URL que anuncia el agente sale del balanceador, que depende de ellos.
  agent_commands = { for agent, port in local.a2a_agents :
    "agent-${agent}" => [agent, "--public-url", var.queue_workers_enabled ? "http://agent-${agent}.${local.internal_domain}:8000" : "${local.services_base_url}:${port}"]
  }
  agent_services_internal = { for name, service in local.services : name => service if service.listener_port == 0 }

  # Usuario de PostgreSQL de cada servicio que entra en Aurora.
  postgres_users = { for name in concat(
    [for name in keys(local.agent_services) : name if name == "ticketing-api" || startswith(name, "agent-")],
    local.queue_workers_on ? concat(["edge"], keys(local.worker_tasks)) : [],
  ) : name => replace(name, "-", "_") }

  postgres_env = local.agents_on ? { for name, user in local.postgres_users : name => {
    POSTGRES__HOST       = try(aws_cloudformation_stack.vector_db_express[0].outputs["Host"], aws_rds_cluster.vector_db[0].endpoint, "")
    POSTGRES__PORT       = "5432"
    POSTGRES__DATABASE   = "genaipocs"
    POSTGRES__USER       = user
    POSTGRES__AUTH       = "aws"
    POSTGRES__SSL        = "require"
    POSTGRES__AWS_REGION = var.region
  } } : {}

  # Cliente y scope llegan firmados por STS; `sub` es el rol, no el cliente.
  mcp_server_env = {
    MCP__AUTH                 = "jwt"
    MCP__ISSUER               = local.outbound_issuer
    MCP__JWKS_URI             = "${local.outbound_issuer}/.well-known/jwks.json"
    MCP__GATEWAY_ROLE_ARN     = local.agents_on ? aws_iam_role.services_task["mcp-gateway"].arn : ""
    MCP__CUSTOMER_CLAIM       = "customer_id"
    MCP__AUTHORIZATION_SERVER = local.cognito_issuer
    FASTMCP_STATELESS_HTTP    = "true"
    TICKETING_API__BASE_URL   = local.ticketing_url
  }

  agent_env = merge(local.model_env, {
    A2A__IDENTITY           = "aws"
    A2A__ISSUER             = local.outbound_issuer
    A2A__JWKS_URI           = "${local.outbound_issuer}/.well-known/jwks.json"
    A2A__ALLOWED_CALLERS    = jsonencode(aws_iam_role.orchestrator[*].arn)
    TICKETING_API__BASE_URL = local.ticketing_url
    # El SDK de A2A abre ~50 spans vacíos por caso (medido en la 15.4).
    OTEL_INSTRUMENTATION_A2A_SDK_ENABLED = "false"
  }, var.queue_workers_enabled ? local.patient_llm_env : {})

  agent_services_env = local.agents_on ? merge(
    { ticketing-api = local.postgres_env["ticketing-api"] },
    {
      mcp-gateway = {
        MCP__AUTH                         = "jwt"
        MCP__EXCHANGER                    = "aws"
        STS__REGION                       = var.region
        MCP__SERVERS                      = jsonencode({ for server, port in local.mcp_servers : server => "http://mcp-${server}.${local.internal_domain}:${port}/mcp" })
        MCP__PUBLIC_URL_TEMPLATE          = "${local.services_base_url}:8100"
        MCP__GATEWAY_AUTH__ISSUER         = local.cognito_issuer
        MCP__GATEWAY_AUTH__JWKS_URI       = "${local.cognito_issuer}/.well-known/jwks.json"
        MCP__GATEWAY_AUTH__AUDIENCE       = aws_cognito_user_pool_client.mcp[0].id
        MCP__GATEWAY_AUTH__CUSTOMER_CLAIM = "custom:customer_id"
        MCP__GATEWAY_AUTH__REQUIRE_SCOPES = "false" # El ID token de Cognito no lleva scopes.
        FASTMCP_STATELESS_HTTP            = "true"
      }
    },
    { for server, port in local.mcp_servers : "mcp-${server}" => merge(local.mcp_server_env, {
      MCP__PUBLIC_URL_TEMPLATE = "http://mcp-${server}.${local.internal_domain}:${port}"
    }) },
    { for agent in keys(local.a2a_agents) : "agent-${agent}" => merge(local.agent_env, local.postgres_env["agent-${agent}"]) },
  ) : {}

  # Qué tokens puede pedir cada rol (`aud`) y con qué etiquetas.
  gateway_audiences      = [for server in keys(local.mcp_servers) : "api://genaipocs-mcp/${server}"]
  orchestrator_audiences = [for agent in keys(local.a2a_agents) : "api://genaipocs-agents/${agent}"]

  aurora_statements = { for name, user in local.postgres_users : name => [{
    Sid      = "Aurora"
    Effect   = "Allow"
    Action   = "rds-db:connect"
    Resource = "arn:aws:rds-db:${var.region}:${data.aws_caller_identity.current.account_id}:dbuser:${local.vector_db_resource_id}/${user}"
  }] }
  model_statement = {
    Sid    = "Models"
    Effect = "Allow"
    Action = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
    # El perfil `eu.` reparte entre regiones de la UE: hace falta el perfil y el modelo.
    Resource = flatten([for model in distinct([var.agents_chat_model_id, var.agents_cheap_model_id]) : [
      "arn:aws:bedrock:${var.region}:${data.aws_caller_identity.current.account_id}:inference-profile/${model}",
      "arn:aws:bedrock:*::foundation-model/${trimprefix(model, "eu.")}",
    ]])
  }
  # Llaman al modelo los especialistas y el triaje.
  uses_models = [for name in keys(local.postgres_users) : name if startswith(name, "agent-") || name == "worker-triage"]

  agent_policies = merge(
    { for name, aurora in local.aurora_statements : name => concat(
      aurora,
      [for statement in [local.model_statement] : statement if contains(local.uses_models, name)],
      lookup(local.worker_queue_statements, name, []),
    ) },
    var.agents_enabled ? { mcp-gateway = [
      {
        Sid       = "TokenPerServer"
        Effect    = "Allow"
        Action    = "sts:GetWebIdentityToken"
        Resource  = "*"
        Condition = merge(local.sts_token_limits, { "ForAllValues:StringEquals" = { "sts:IdentityTokenAudience" = local.gateway_audiences } })
      },
      {
        # Aparte: a este permiso IAM solo le pasa las etiquetas, no el `aud` ni la duración.
        Sid      = "SignedTags"
        Effect   = "Allow"
        Action   = "sts:TagGetWebIdentityToken"
        Resource = "*"
        Condition = {
          Null                        = { "aws:TagKeys" = "false" }
          "ForAllValues:StringEquals" = { "aws:TagKeys" = ["customer_id", "scope"] }
        }
      }
    ] } : {},
  )

  task_roles = { for name in keys(local.services_and_workers) : name => name == "worker-cases" ? {
    name = one(aws_iam_role.orchestrator[*].name)
    arn  = one(aws_iam_role.orchestrator[*].arn)
    } : {
    name = aws_iam_role.services_task[name].name
    arn  = aws_iam_role.services_task[name].arn
  } }

  # `Null = false`: ForAllValues también se cumple cuando la clave falta.
  sts_token_limits = {
    Null                  = { "sts:IdentityTokenAudience" = "false" }
    NumericLessThanEquals = { "sts:DurationSeconds" = "300" }
    StringEquals          = { "sts:SigningAlgorithm" = "RS256" }
  }
}

# Los requisitos se comprueban al planificar, antes de crear nada que cobre.
resource "terraform_data" "agents_requirements" {
  count = var.agents_enabled ? 1 : 0

  lifecycle {
    precondition {
      condition     = var.services_enabled && var.vector_db_enabled && var.outbound_identity_enabled
      error_message = "agents_enabled exige services_enabled, vector_db_enabled (Aurora) y outbound_identity_enabled (tokens de STS)."
    }
  }
}

# ---------- Identidad ----------

# Activa en la cuenta los JWT de STS para servicios propios. Capa base: sin coste ni recursos en
# marcha; con ella activa, ningún rol puede pedir tokens si su política no lo permite.
resource "aws_iam_outbound_web_identity_federation" "this" {
  count = var.outbound_identity_enabled ? 1 : 0
}

# El orquestador: único que puede llamar a los especialistas. Es el rol de worker-cases; sin los workers,
# lo asume quien prueba desde su equipo.
data "aws_iam_policy_document" "orchestrator_trust" {
  count = var.agents_enabled ? 1 : 0
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
  dynamic "statement" {
    for_each = var.queue_workers_enabled ? [] : [1]
    content {
      actions = ["sts:AssumeRole"]
      principals {
        type        = "AWS"
        identifiers = ["arn:aws:iam::${data.aws_caller_identity.current.account_id}:root"]
      }
    }
  }
}

resource "aws_iam_role" "orchestrator" {
  count                = var.agents_enabled ? 1 : 0
  name                 = "${local.name}-orchestrator"
  assume_role_policy   = data.aws_iam_policy_document.orchestrator_trust[0].json
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "orchestrator" {
  count = var.agents_enabled ? 1 : 0
  name  = "call-agents"
  role  = aws_iam_role.orchestrator[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "TokenPerAgent"
      Effect    = "Allow"
      Action    = "sts:GetWebIdentityToken"
      Resource  = "*"
      Condition = merge(local.sts_token_limits, { "ForAllValues:StringEquals" = { "sts:IdentityTokenAudience" = local.orchestrator_audiences } })
    }]
  })
}

resource "aws_iam_role_policy" "agent_services" {
  for_each = { for name, statements in local.agent_policies : name => statements if local.agents_on }
  name     = "service"
  role     = local.task_roles[each.key].name
  policy   = jsonencode({ Version = "2012-10-17", Statement = each.value })
}

# Un cliente de Cognito propio: un token del edge no sirve en el gateway, ni al revés.
resource "aws_cognito_user_pool_client" "mcp" {
  count        = local.agents_on ? 1 : 0
  name         = "${local.name}-mcp"
  user_pool_id = aws_cognito_user_pool.services[0].id

  explicit_auth_flows           = ["ALLOW_ADMIN_USER_PASSWORD_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"]
  prevent_user_existence_errors = "ENABLED"
  # Nadie elige de qué cliente es: se lee, pero solo lo cambia el administrador.
  read_attributes  = ["custom:customer_id"]
  write_attributes = ["email"]

  id_token_validity      = 15
  access_token_validity  = 15
  refresh_token_validity = 1
  token_validity_units {
    id_token      = "minutes"
    access_token  = "minutes"
    refresh_token = "hours"
  }
}

# ---------- Nombres internos ----------
# Zona privada de Route 53 que gestiona Cloud Map: gratis si se borra antes de 12 horas.

resource "aws_service_discovery_private_dns_namespace" "agents" {
  count       = local.agents_on ? 1 : 0
  name        = local.internal_domain
  description = "Servicios internos de la fase 13.7"
  vpc         = data.aws_vpc.default[0].id
  tags        = local.ephemeral_tags
}

resource "aws_service_discovery_service" "agents" {
  for_each = local.agent_services_internal
  name     = each.key

  dns_config {
    namespace_id = aws_service_discovery_private_dns_namespace.agents[0].id
    dns_records {
      type = "A"
      ttl  = 10
    }
  }

  # El estado lo pone ECS con el healthCheck del contenedor.
  health_check_custom_config {}

  # El provider no lee de vuelta el bloque vacío: sin esto, cada plan reemplaza los siete registros y
  # corta el DNS interno (visto en la 13.7).
  lifecycle {
    ignore_changes = [health_check_custom_config]
  }
}
