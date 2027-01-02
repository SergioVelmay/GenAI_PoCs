# Fase 13.7: servicios de la aplicación en ECS Fargate, con las imágenes comunes de GHCR (variante
# `aws-`, firmadas en la CI) fijadas por digest. Aquí, lo común (red, balanceador, ECS) y la primera
# parte: la puerta pública (edge) y retrieval, los dos sobre S3 Vectors. La segunda (MCP, agentes y
# ticketing_api) está en services_agents.tf. Desactivado por defecto (services_enabled).
#
#   Azure (14 B.5)                     AWS (13.7)                          GCP (15.4)
#   Container Apps (escala a cero)     ECS Fargate (mínimo 1 tarea)        Cloud Run (escala a cero)
#   Ingress de Envoy                   Application Load Balancer           Front de Cloud Run
#   Managed Identity                   Rol de tarea (IAM)                  Cuenta de servicio adjunta
#   Sidecar del collector              Sidecar del collector en la tarea   Sidecar del collector
#   JWT de Entra ID                    JWT de Cognito                      ID token de Google
#
# Coste (eu-north-1, API de precios, 01-01-2027, 0,91 €/$) mientras existe, haya tráfico o no:
# ~0,11 €/h la primera parte (3 tareas ARM de 0,5 vCPU y 1 GB, balanceador y 5 IPv4 públicas). Por
# eso es capa efímera (layer = ephemeral): a diferencia de Container Apps y Cloud Run, ni el
# balanceador ni un servicio de ECS bajan a 0 € en reposo. Memoria: 1 GB sobra (5-7 % de 2 GB,
# medido en la primera parte).
#
# Red: VPC por defecto, sin NAT Gateway. Las tareas llevan IP pública solo para salir (GHCR,
# Bedrock, S3 Vectors); de entrada, únicamente el balanceador. El balanceador solo responde a
# services_client_cidr. Sin dominio propio no hay certificado: HTTP, para una sesión de prueba con
# datos sintéticos y usuarios de usar y tirar. HTTPS llega con CloudFront o un dominio.
#
# IP del cliente (lección de la 14 B.5): uvicorn solo se fía de X-Forwarded-For si viene de las dos
# subredes del balanceador. El balanceador añade la IP real al final, así que una cabecera
# falsificada por el cliente no cuenta.

locals {
  # Lo que cambia entre servicios. listener_port = 0: interno, sin balanceador y con nombre DNS
  # (services_agents.tf). Las variables de entorno van aparte (services_env) para no crear un ciclo
  # con los roles.
  service_defaults = {
    port          = 8000
    listener_port = 0
    cpu           = 512
    memory        = 1024
    count         = 1
    command       = []
  }
  services = var.services_enabled ? merge({
    # Dos tareas en dos zonas: con una, pararla dejó 30 s sin servicio (medido en la 13.7).
    edge      = merge(local.service_defaults, { image = var.edge_image, listener_port = 80, count = 2, command = local.forwarded_allow_ips })
    retrieval = merge(local.service_defaults, { image = var.retrieval_image, listener_port = 8080, command = local.forwarded_allow_ips })
  }, local.agent_services) : {}
  services_command = { for name, service in local.services_and_workers : name => lookup(local.agent_commands, name, service.command) }
  # Más los workers (queue_workers.tf), que comparten clúster, logs y definición de tarea.
  services_and_workers = merge(local.services, local.worker_tasks)
  services_public      = { for name, service in local.services : name => service if service.listener_port > 0 }
  # Los que buscan en S3 Vectors: cada uno, con el permiso de lectura del índice.
  services_with_retrieval = toset([for name in ["edge", "retrieval", "agent-refunds", "agent-knowledge"] : name if contains(keys(local.services), name)])
  services_count          = var.services_enabled ? 1 : 0
  services_ports          = { from = 8000, to = 8103 }
  # El balanceador exige dos zonas; una tercera solo sumaría otra IPv4 de pago.
  services_subnets = var.services_enabled ? slice(sort(data.aws_subnets.default[0].ids), 0, 2) : []

  # Retrieval sobre S3 Vectors con los embeddings de Titan: los mismos que en la ingesta (13.4).
  s3_vectors_retrieval_env = {
    RETRIEVAL__BACKEND          = "s3_vectors"
    RETRIEVAL__EMBEDDINGS       = "bedrock"
    BEDROCK__REGION             = var.region
    BEDROCK__EMBEDDING_MODEL_ID = "amazon.titan-embed-text-v2:0"
    S3_VECTORS__REGION          = var.region
    S3_VECTORS__BUCKET_NAME     = aws_s3vectors_vector_bucket.knowledge.vector_bucket_name
    S3_VECTORS__INDEX_NAME      = aws_s3vectors_index.knowledge.index_name
  }

  services_telemetry_env = var.observability_enabled ? {
    TELEMETRY__EXPORTER      = "otlp"
    TELEMETRY__OTLP_ENDPOINT = "http://127.0.0.1:4318"
    TELEMETRY__LOG_FORMAT    = "json"
    } : {
    TELEMETRY__EXPORTER   = "none"
    TELEMETRY__LOG_FORMAT = "json"
  }

  services_env = {
    for service in keys(local.services_and_workers) : service => merge(
      local.services_telemetry_env,
      contains(local.services_with_retrieval, service) ? local.s3_vectors_retrieval_env : {},
      lookup(local.agent_services_env, service, {}),
      lookup(local.worker_env, service, {}),
      {
        ENVIRONMENT             = var.environment
        TELEMETRY__SERVICE_NAME = "genaipocs-${service}"
      },
      service == "edge" ? {
        EDGE__AUTH          = "jwt"
        EDGE__ISSUER        = "https://cognito-idp.${var.region}.amazonaws.com/${aws_cognito_user_pool.services[0].id}"
        EDGE__JWKS_URI      = "https://cognito-idp.${var.region}.amazonaws.com/${aws_cognito_user_pool.services[0].id}/.well-known/jwks.json"
        EDGE__AUDIENCE      = aws_cognito_user_pool_client.services[0].id
        EDGE__PLAN_CLAIM    = "custom:plan"
        EDGE__CASES_BACKEND = local.queue_workers_on ? "postgres" : "disabled" # Sin workers, nadie los atiende.
        # El `sub` de Cognito no es el cliente de Genaipocs.
        EDGE__CUSTOMER_CLAIM = "custom:customer_id"
        EDGE__ANSWER_MODE    = "extractive"
        # S3 Vectors solo hace vector: con hybrid (por defecto) cada /ask da 503.
        EDGE__RETRIEVAL_STRATEGY = "vector"
      } : {},
      service == "edge" ? try(local.postgres_env["edge"], {}) : {},
    )
  }

  # El ENTRYPOINT de las dos imágenes arranca uvicorn en el 8000; por defecto solo confía en
  # 127.0.0.1 para leer X-Forwarded-For.
  forwarded_allow_ips = ["--forwarded-allow-ips", join(",", [for subnet in data.aws_subnet.services : subnet.cidr_block])]
}

data "aws_subnet" "services" {
  count = length(local.services_subnets)
  id    = local.services_subnets[count.index]
}

# ---------- Red: cliente → balanceador → tareas ----------

resource "aws_security_group" "services_alb" {
  count       = local.services_count
  name        = "${local.name}-services-alb"
  description = "Balanceador de los servicios: entrada solo desde la IP de quien prueba."
  vpc_id      = data.aws_vpc.default[0].id

  dynamic "ingress" {
    for_each = local.services_public
    content {
      description = ingress.key
      from_port   = ingress.value.listener_port
      to_port     = ingress.value.listener_port
      protocol    = "tcp"
      cidr_blocks = [var.services_client_cidr]
    }
  }

  egress {
    description = "Tareas de la VPC"
    from_port   = local.services_ports.from
    to_port     = local.services_ports.to
    protocol    = "tcp"
    cidr_blocks = [data.aws_vpc.default[0].cidr_block]
  }
}

resource "aws_security_group" "services_tasks" {
  count       = local.services_count
  name        = "${local.name}-services-tasks"
  description = "Tareas de los servicios: entrada solo desde el balanceador y entre ellas."
  vpc_id      = data.aws_vpc.default[0].id

  ingress {
    description     = "Balanceador"
    from_port       = local.services_ports.from
    to_port         = local.services_ports.to
    protocol        = "tcp"
    security_groups = [aws_security_group.services_alb[0].id]
  }

  egress {
    description = "GHCR y las API de AWS"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  dynamic "ingress" {
    for_each = var.agents_enabled ? [1] : []
    content {
      description = "Entre servicios: gateway, MCP, agentes y ticketing_api"
      from_port   = local.services_ports.from
      to_port     = local.services_ports.to
      protocol    = "tcp"
      self        = true
    }
  }

  dynamic "egress" {
    for_each = var.agents_enabled ? [1] : []
    content {
      description = "Entre servicios"
      from_port   = local.services_ports.from
      to_port     = local.services_ports.to
      protocol    = "tcp"
      self        = true
    }
  }

  # Aurora en configuración exprés no tiene VPC: se entra por su pasarela pública, con TLS e IAM.
  dynamic "egress" {
    for_each = var.agents_enabled ? [1] : []
    content {
      description = "Pasarela de Aurora"
      from_port   = 5432
      to_port     = 5432
      protocol    = "tcp"
      cidr_blocks = ["0.0.0.0/0"]
    }
  }
}

resource "aws_lb" "services" {
  count                      = local.services_count
  name                       = "${local.name}-services"
  load_balancer_type         = "application"
  security_groups            = [aws_security_group.services_alb[0].id]
  subnets                    = local.services_subnets
  drop_invalid_header_fields = true
  # El SSE del edge manda un latido cada 15 s: 60 s de inactividad no lo cortan.
  idle_timeout               = 60
  enable_deletion_protection = false
  tags                       = local.ephemeral_tags

  lifecycle {
    precondition {
      condition     = can(cidrhost(var.services_client_cidr, 0)) && endswith(var.services_client_cidr, "/32")
      error_message = "services_enabled exige services_client_cidr con una sola IP (/32): el balanceador no se abre a internet."
    }
  }
}

resource "aws_lb_target_group" "services" {
  for_each = local.services_public

  name                 = "${local.name}-${each.key}"
  port                 = each.value.port
  protocol             = "HTTP"
  target_type          = "ip"
  vpc_id               = data.aws_vpc.default[0].id
  deregistration_delay = 30

  health_check {
    path                = "/health"
    matcher             = "200"
    interval            = 15
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }
}

resource "aws_lb_listener" "services" {
  for_each = local.services_public

  load_balancer_arn = aws_lb.services[0].arn
  port              = each.value.listener_port
  protocol          = "HTTP"

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.services[each.key].arn
  }
}

# ---------- Identidad de los clientes del edge ----------
# Cognito Lite: gratis hasta 10.000 usuarios al mes. El edge valida el ID token (su `aud` es el
# cliente; el access token de Cognito no lleva `aud`) y lee el plan de un atributo que solo cambia
# el administrador. Sin registro propio: los usuarios de prueba se crean a mano.

resource "aws_cognito_user_pool" "services" {
  count          = local.services_count
  name           = "${local.name}-edge"
  user_pool_tier = "LITE"

  admin_create_user_config {
    allow_admin_create_user_only = true
  }

  schema {
    name                = "plan"
    attribute_data_type = "String"
    mutable             = true
    string_attribute_constraints {
      min_length = 1
      max_length = 20
    }
  }

  # El cliente de Genaipocs del usuario: lo lee el gateway MCP (services_agents.tf).
  schema {
    name                = "customer_id"
    attribute_data_type = "String"
    mutable             = true
    string_attribute_constraints {
      min_length = 1
      max_length = 64
    }
  }
}

resource "aws_cognito_user_pool_client" "services" {
  count        = local.services_count
  name         = "${local.name}-edge"
  user_pool_id = aws_cognito_user_pool.services[0].id

  explicit_auth_flows           = ["ALLOW_ADMIN_USER_PASSWORD_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"]
  prevent_user_existence_errors = "ENABLED"
  # Nadie puede subirse el plan ni elegir de qué cliente es: se leen, pero no se escriben.
  read_attributes  = ["custom:customer_id", "custom:plan"]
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

# ---------- Identidad de las tareas ----------

resource "aws_iam_role" "services_execution" {
  count              = local.services_count
  name               = "${local.name}-services-execution"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_trust.json
}

# Arrancar la tarea y escribir sus logs. Sin permisos de ECR: las imágenes son públicas (GHCR).
data "aws_iam_policy_document" "services_execution" {
  count = local.services_count
  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [for group in aws_cloudwatch_log_group.services : "${group.arn}:*"]
  }
}

resource "aws_iam_role_policy" "services_execution" {
  count  = local.services_count
  name   = "logs"
  role   = aws_iam_role.services_execution[0].id
  policy = data.aws_iam_policy_document.services_execution[0].json
}

# worker-cases usa el del orquestador (services_agents.tf): es a quien esperan los especialistas.
resource "aws_iam_role" "services_task" {
  for_each           = { for name, task in local.services_and_workers : name => task if name != "worker-cases" }
  name               = "${local.name}-${each.key}-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_trust.json
}

# Solo lectura: buscar en el índice y calcular el embedding de la consulta.
data "aws_iam_policy_document" "services_retrieval" {
  count = local.services_count
  statement {
    sid       = "SearchVectors"
    actions   = ["s3vectors:QueryVectors", "s3vectors:GetVectors"]
    resources = [aws_s3vectors_index.knowledge.index_arn]
  }
  statement {
    sid       = "QueryEmbeddings"
    actions   = ["bedrock:InvokeModel"]
    resources = ["arn:aws:bedrock:${var.region}::foundation-model/amazon.titan-embed-text-v2:0"]
  }
}

resource "aws_iam_role_policy" "services_retrieval" {
  for_each = local.services_with_retrieval
  name     = "retrieval"
  role     = aws_iam_role.services_task[each.key].id
  policy   = data.aws_iam_policy_document.services_retrieval[0].json
}

resource "aws_iam_role_policy_attachment" "services_collector" {
  for_each   = var.observability_enabled ? local.services_and_workers : {}
  role       = local.task_roles[each.key].name
  policy_arn = aws_iam_policy.otel_collector[0].arn
}

# ---------- ECS Fargate ----------

resource "aws_cloudwatch_log_group" "services" {
  for_each          = local.services_and_workers
  name              = "/genaipocs/${var.environment}/${each.key}"
  retention_in_days = 3
}

resource "aws_ecs_cluster" "services" {
  count = local.services_count
  name  = "${local.name}-services"
  tags  = local.ephemeral_tags

  # Container Insights cobra por métrica; los servicios ya mandan las suyas por el collector.
  setting {
    name  = "containerInsights"
    value = "disabled"
  }
}

resource "aws_ecs_task_definition" "services" {
  for_each = local.services_and_workers

  family                   = "${local.name}-${each.key}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = each.value.cpu
  memory                   = each.value.memory
  execution_role_arn       = aws_iam_role.services_execution[0].arn
  task_role_arn            = local.task_roles[each.key].arn

  # Graviton: un 20 % más barato que x86. Las imágenes de la CI son multiarquitectura.
  runtime_platform {
    cpu_architecture        = "ARM64"
    operating_system_family = "LINUX"
  }

  container_definitions = jsonencode(concat(
    [merge(
      {
        name                   = each.key
        image                  = each.value.image
        essential              = true
        portMappings           = contains(keys(local.worker_tasks), each.key) ? [] : [{ containerPort = each.value.port, protocol = "tcp" }]
        environment            = [for key, value in local.services_env[each.key] : { name = key, value = value }]
        readonlyRootFilesystem = true
        # ECS manda SIGTERM: uvicorn cierra las peticiones y el SDK vacía sus trazas (13.5: con
        # SIGKILL se pierde el lote entero).
        stopTimeout = 30
        logConfiguration = {
          logDriver = "awslogs"
          options = {
            "awslogs-group"         = aws_cloudwatch_log_group.services[each.key].name
            "awslogs-region"        = var.region
            "awslogs-stream-prefix" = "app"
          }
        }
      },
      length(local.services_command[each.key]) > 0 ? { command = local.services_command[each.key] } : {},
      # La imagen de los agentes arranca `orchestrator.serve`; los workers, el consumidor de colas.
      contains(keys(local.worker_tasks), each.key) ? { entryPoint = ["python", "-m", "orchestrator.worker"] } : {},
      # Sin balanceador, es ECS quien mira si responde, y solo entonces lo publica en el DNS. Un worker
      # no escucha en ningún puerto: si falla, su proceso termina y ECS lanza otro.
      each.value.listener_port > 0 || contains(keys(local.worker_tasks), each.key) ? {} : {
        healthCheck = {
          command     = ["CMD", "python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:${each.value.port}/health', timeout=3)"]
          interval    = 10
          timeout     = 5
          retries     = 3
          startPeriod = 60
        }
      },
      # Al parar, ECS sigue el orden inverso: primero la aplicación y después el collector.
      var.observability_enabled ? { dependsOn = [{ containerName = "collector", condition = "START" }] } : {},
    )],
    var.observability_enabled ? [{
      name                   = "collector"
      image                  = var.collector_image
      essential              = false
      command                = ["--config=env:OTELCOL_CONFIG"]
      readonlyRootFilesystem = true
      stopTimeout            = 30
      environment = [
        { name = "OTELCOL_CONFIG", value = file("${path.module}/../../otel/collector-aws.yaml") },
        { name = "AWS_REGION", value = var.region },
        { name = "ENVIRONMENT", value = var.environment },
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.services[each.key].name
          "awslogs-region"        = var.region
          "awslogs-stream-prefix" = "collector"
        }
      }
    }] : [],
  ))

  lifecycle {
    precondition {
      condition     = can(regex("^ghcr\\.io/.+@sha256:[0-9a-f]{64}$", each.value.image))
      error_message = "${each.key} exige su imagen de GHCR y fijada por digest: una etiqueta se mueve."
    }
  }
}

resource "aws_ecs_service" "services" {
  for_each = local.services

  name            = each.key
  cluster         = aws_ecs_cluster.services[0].id
  task_definition = aws_ecs_task_definition.services[each.key].arn
  launch_type     = "FARGATE"
  desired_count   = each.value.count
  tags            = local.ephemeral_tags
  propagate_tags  = "SERVICE"

  health_check_grace_period_seconds = each.value.listener_port > 0 ? 90 : null
  # El apply termina cuando la tarea responde, no cuando ECS acepta el servicio.
  wait_for_steady_state = true

  network_configuration {
    subnets          = local.services_subnets
    security_groups  = [aws_security_group.services_tasks[0].id]
    assign_public_ip = true # Sin NAT Gateway (~0,04 €/h): salida directa, sin entrada desde fuera.
  }

  dynamic "load_balancer" {
    for_each = each.value.listener_port > 0 ? [1] : []
    content {
      target_group_arn = aws_lb_target_group.services[each.key].arn
      container_name   = each.key
      container_port   = each.value.port
    }
  }

  dynamic "service_registries" {
    for_each = each.value.listener_port > 0 ? [] : [1]
    content {
      registry_arn = aws_service_discovery_service.agents[each.key].arn
    }
  }

  # Una revisión que no arranca vuelve sola a la anterior en lugar de reintentar sin fin.
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  timeouts {
    create = "10m"
    update = "10m"
    delete = "15m"
  }

  depends_on = [
    aws_lb_listener.services,
    aws_iam_role_policy.services_execution,
    aws_iam_role_policy.services_retrieval,
    aws_iam_role_policy.agent_services,
    aws_iam_role_policy_attachment.services_collector,
  ]
}
