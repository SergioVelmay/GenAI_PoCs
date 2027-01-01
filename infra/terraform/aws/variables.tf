variable "region" {
  description = "Región del proyecto de AWS (fase 13.1: la cuenta de la nueva experiencia solo tiene eu-north-1)."
  type        = string
  default     = "eu-north-1"
}

variable "profile" {
  description = "Perfil de AWS CLI (SSO). null = cadena de credenciales por defecto (OIDC en CI)."
  type        = string
  default     = null
}

variable "project" {
  type    = string
  default = "genaipocs"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "embedding_dimensions" {
  description = "Debe coincidir con EMBEDDING_DIMENSIONS del código (Titan v2 a 1024)."
  type        = number
  default     = 1024
}

variable "max_deliveries" {
  description = "Entregas antes de mandar el mensaje a la DLQ (maxReceiveCount)."
  type        = number
  default     = 5
}

variable "budget_limit_eur" {
  description = "Tope mensual de todo el gasto en euros, en bruto (13.2: 1 € de la capa base + 31 € de la efímera, recalculada del crédito restante del plan Free). AWS Budgets solo admite USD: se convierte con eur_per_usd."
  type        = number
  default     = 32
}

variable "budget_alert_thresholds" {
  description = "Porcentajes de gasto real que avisan por correo (más el aviso de previsión al 100 %)."
  type        = list(number)
  default     = [50, 90, 100]
}

variable "eur_per_usd" {
  description = "Tipo USD -> EUR (el mismo que COSTS__EUR_PER_USD del .env; lista de precios de Azure, 08-12-2026)."
  type        = number
  default     = 0.91
}

variable "budget_email" {
  description = "Correo que recibe la alerta de presupuesto."
  type        = string
  sensitive   = true # repo público: ni en los logs de la CI (13.2)
}

# ---------- Fase 6.4: AgentCore Gateway (MCP) ----------

variable "agentcore_enabled" {
  description = "Fase 7.4: crea AgentCore Memory y, si hay imagen, AgentCore Runtime."
  type        = bool
  default     = false
}

variable "bedrock_guardrail_enabled" {
  description = "Fase 8.4: crea el guardrail de Bedrock del harness (pago por uso)."
  type        = bool
  default     = false
}

variable "document_parsing_enabled" {
  description = "Pasada 3.P3: proyecto de Bedrock Data Automation (SYNC, Markdown) y su política para el indexer (0,010 $/página, sin coste fijo)."
  type        = bool
  default     = false
}

variable "document_events_enabled" {
  description = "Pasada 3.P5: bucket de documentos con avisos S3 -> EventBridge -> cola del indexer (~0 $: eventos gratis, se paga el almacenamiento)."
  type        = bool
  default     = false
}

variable "event_log_enabled" {
  description = "Pasada 3.P7: MSK Serverless (IAM) para el log tipo Kafka. ~0,75 $/h por clúster (~550 $/mes): solo efímero."
  type        = bool
  default     = false
}

variable "vector_db_enabled" {
  description = "Pasada 4.P3: Aurora PostgreSQL serverless (0-2 ACU, pausa a 0) con IAM y pgvector para PgRetrieval. Encendida, 0,14 $/ACU-h en eu-north-1; en pausa, solo almacenamiento."
  type        = bool
  default     = false
}

variable "vector_db_express" {
  description = "Fase 13.6: con vector_db_enabled, Aurora con la configuración exprés (vector_db_express.tf), la única que admite el plan Free: sin VPC ni filtro por IP, solo IAM."
  type        = bool
  default     = false
}

variable "vector_db_client_cidr" {
  description = "Pasada 4.P3: tu IP pública con máscara (203.0.113.7/32), la única que llega al 5432 mientras no haya red privada (fase 13)."
  type        = string
  default     = ""
}

variable "vector_db_engine_version" {
  description = "Pasada 4.P3: versión de Aurora PostgreSQL (la familia del parameter group sale de la mayor). Escala a 0 ACU desde la 16.3 y la 17.4."
  type        = string
  default     = "17.12"
}

variable "vector_db_user" {
  description = "Pasada 4.P3: usuario de base de datos con rds_iam que usan las aplicaciones (POSTGRES__USER)."
  type        = string
  default     = "genaipocs_app"
}

variable "comprehend_pii_enabled" {
  description = "Pasada 8.P3: permiso comprehend:DetectPiiEntities para los roles del agente (pago por uso, sin recurso)."
  type        = bool
  default     = false
}

variable "agentcore_container_uri" {
  description = "Imagen ARM64 del agente en ECR (fase 13). Vacío = sin Runtime."
  type        = string
  default     = ""
}

variable "agentcore_flavor" {
  description = "Sabor que corre dentro del contenedor del Runtime."
  type        = string
  default     = "strands"

  validation {
    condition     = contains(["native", "langgraph", "llamaindex", "maf", "strands"], var.agentcore_flavor)
    error_message = "Sabor de framework desconocido (los gestionados no se alojan a sí mismos)."
  }
}

variable "agentcore_event_expiry_days" {
  description = "Retención de los eventos de memoria a corto plazo (días, 7-365)."
  type        = number
  default     = 30
}

variable "agentcore_harness_enabled" {
  description = "Pasada 7.P4: el agente como AgentCore harness (inline functions). Pago por uso (tokens + microVM por sesión)."
  type        = bool
  default     = false
}

variable "agentcore_harness_model_id" {
  description = "Perfil de inferencia del harness (el mismo modelo que BEDROCK__CHAT_MODEL_ID)."
  type        = string
  default     = "eu.amazon.nova-2-lite-v1:0"
}

variable "mcp_gateway_enabled" {
  description = "Crea el MCP Gateway. false hasta tener los servidores MCP en HTTPS (fase 13)."
  type        = bool
  default     = false
}

variable "mcp_server_urls" {
  description = "Endpoint HTTPS /mcp de cada servidor (catalog, ticketing, refunds)."
  type        = map(string)
  default     = {}

  validation {
    condition     = alltrue([for k, v in var.mcp_server_urls : contains(["catalog", "ticketing", "refunds"], k) && startswith(v, "https://")])
    error_message = "Claves catalog|ticketing|refunds y URLs https://."
  }
}

variable "mcp_oidc_discovery_url" {
  description = "OpenID configuration del IdP (Cognito user pool): .../.well-known/openid-configuration."
  type        = string
  default     = ""
}

variable "mcp_gateway_audience" {
  description = "Audience que deben traer los tokens de los agentes (MCP__AUDIENCE_TEMPLATE)."
  type        = string
  default     = "api://genaipocs-mcp/gateway"
}

variable "mcp_oauth_client_id" {
  description = "Cliente OAuth del gateway en el IdP (write-only: no queda en el estado)."
  type        = string
  default     = null
  ephemeral   = true
}

variable "mcp_oauth_client_secret" {
  type      = string
  default   = null
  sensitive = true
  ephemeral = true
}

variable "mcp_oauth_credentials_version" {
  description = "Incrementar para rotar el cliente OAuth (argumentos write-only)."
  type        = number
  default     = 1
}

variable "mcp_policy_mode" {
  description = "Pasada 6.P2: modo de AgentCore Policy en el gateway. Empezar en LOG_ONLY y pasar a ENFORCE tras revisar los logs."
  type        = string
  default     = "LOG_ONLY"
  validation {
    condition     = contains(["LOG_ONLY", "ENFORCE"], var.mcp_policy_mode)
    error_message = "LOG_ONLY o ENFORCE."
  }
}

variable "partner_enabled" {
  description = "Pasada 6.P3: API del partner como target OpenAPI con OAuth 3LO (AgentCore Identity). Exige mcp_gateway_enabled."
  type        = bool
  default     = false
}

variable "partner_api_url" {
  description = "URL base HTTPS de la API del partner."
  type        = string
  default     = "https://partner.genaipocs.example"
  validation {
    condition     = startswith(var.partner_api_url, "https://")
    error_message = "La API del partner va por HTTPS."
  }
}

variable "partner_issuer" {
  description = "Issuer OAuth del partner."
  type        = string
  default     = "https://partner.genaipocs.example"
}

variable "partner_authorize_url" {
  description = "Endpoint de autorización del partner (lo abre el navegador del cliente)."
  type        = string
  default     = "https://partner.genaipocs.example/oauth/authorize"
}

variable "partner_token_url" {
  description = "Endpoint de token del partner."
  type        = string
  default     = "https://partner.genaipocs.example/oauth/token"
}

variable "partner_return_url" {
  description = "Adónde vuelve el cliente tras autorizar (la app de Genaipocs). Debe estar en la workload identity del gateway."
  type        = string
  default     = "https://app.genaipocs.example/partner/linked"
}

variable "partner_client_id" {
  description = "Cliente de Genaipocs en el partner (write-only)."
  type        = string
  default     = null
  sensitive   = true
  ephemeral   = true
}

variable "partner_client_secret" {
  description = "Secreto del cliente en el partner (write-only: no queda en el estado)."
  type        = string
  default     = null
  sensitive   = true
  ephemeral   = true
}

variable "partner_credentials_version" {
  description = "Incrementar para rotar el cliente OAuth del partner."
  type        = number
  default     = 1
}

variable "agent_registry_enabled" {
  description = "Pasada 6.P1: crea el registro de servidores MCP en AWS Agent Registry (~0 $: gratis hasta 5000 registros)."
  type        = bool
  default     = false
}

variable "agent_registry_auto_approve" {
  description = "APPROVE_ALL: los registros se aprueban solos. Solo para desarrollo; en producción aprueba un curador."
  type        = bool
  default     = false
}

variable "queue_workers_enabled" {
  description = "Fase 10.6: workers de casos en ECS Fargate con autoescalado por la cola SQS support-emails."
  type        = bool
  default     = false
}

variable "queue_worker_image" {
  description = "Imagen del orquestador (services/orchestrator/Dockerfile) en ECR (fase 13)."
  type        = string
  default     = ""
}

variable "queue_worker_max_tasks" {
  description = "Techo de tareas: el que permite la cuota del modelo (scripts/capacity_plan.py)."
  type        = number
  default     = 4
}

variable "queue_worker_messages_per_task" {
  description = "Objetivo de la política: mensajes visibles por tarea en marcha (backlog per task)."
  type        = number
  default     = 8
}

# ---------- Fase 11.7: observabilidad (observability.tf) ----------

variable "observability_enabled" {
  description = "Crea los grupos de logs, el grupo de X-Ray, la política del collector ADOT y las alarmas."
  type        = bool
  default     = false
}

variable "llm_daily_budget_eur" {
  description = "Presupuesto diario de modelos en euros (domain/slo.py COST_BUDGET): base de la alarma de coste."
  type        = number
  default     = 20
}

# ---------- Pasada 5.P: Bedrock Evaluations (bedrock_evals.tf) ----------

variable "bedrock_evals_enabled" {
  description = "Crea el bucket y el rol de servicio de Bedrock Evaluations (sin coste en reposo)."
  type        = bool
  default     = false
}

variable "bedrock_evals_evaluator_model_id" {
  description = "Evaluador (BEDROCK_EVAL__EVALUATOR_MODEL_ID): perfil entre regiones o modelo base."
  type        = string
  default     = "eu.anthropic.claude-sonnet-4-6"
}

variable "bedrock_evals_retention_days" {
  description = "Días que se guardan datasets y resultados de las evaluaciones."
  type        = number
  default     = 30

  validation {
    condition     = var.bedrock_evals_retention_days >= 1
    error_message = "Al menos un día: el job tiene que poder leer el dataset y escribir el resultado."
  }
}

# ---------- Pasada 9.P1: espera humana con SLA (case_review.tf) ----------

variable "case_review_enabled" {
  description = "Colas de revisión, máquina de estados de Step Functions y Pipe desde case-outcomes (~0 $ en reposo)."
  type        = bool
  default     = false
}

variable "review_sla_seconds" {
  description = "Plazo para decidir un caso pendiente; al vencer, el dominio lo escala (12 h, como en GCP)."
  type        = number
  default     = 43200

  validation {
    condition     = var.review_sla_seconds >= 60 && var.review_sla_seconds <= 2592000
    error_message = "Entre 1 minuto y 30 días (el mismo rango que en GCP; Step Functions admite hasta un año)."
  }
}

# ---------- Pasada 12.P4: MLflow App y permisos de LLMOps (llmops.tf) ----------

variable "llmops_enabled" {
  description = "Crea la MLflow App serverless (sin coste por horas), su bucket y rol, y la política de LLMOps."
  type        = bool
  default     = false
}

# ---------- Pasada 12.P5: evaluación online gestionada (online_eval.tf) ----------

variable "online_eval_enabled" {
  description = "AgentCore Evaluations online sobre el booking agent (requiere el Runtime). Pago por evaluación."
  type        = bool
  default     = false
}

# ---------- Fase 13.3: red de seguridad de costes (sweeper.tf y etiquetas de main.tf) ----------

variable "ephemeral_expires_on" {
  description = "Caducidad de la capa efímera (etiqueta expires_on): fecha AAAA-MM-DD (medianoche UTC) o instante con zona. Vacío = sin etiqueta, y el barrido trata lo efímero como caducado."
  type        = string
  default     = ""

  validation {
    condition     = var.ephemeral_expires_on == "" || can(regex("^\\d{4}-\\d{2}-\\d{2}(T\\d{2}:\\d{2}(:\\d{2})?(Z|[+-]\\d{2}:\\d{2}))?$", var.ephemeral_expires_on))
    error_message = "AAAA-MM-DD o AAAA-MM-DDTHH:MM[:SS]Z (con zona: el barrido no adivina la hora local)."
  }
}

variable "sweeper_enabled" {
  description = "Lambda del barrido (cada hora con EventBridge Scheduler y con el aviso del presupuesto por SNS) con permiso de borrar solo lo etiquetado layer = ephemeral (~0 € en reposo, dentro de la capa gratuita)."
  type        = bool
  default     = false
}

variable "sweeper_apply" {
  description = "true = borra lo efímero caducado (desde la 13.7); false = simulacro (solo deja en el log lo que borraría)."
  type        = bool
  default     = true
}

variable "sweeper_budget_kill_ratio" {
  description = "Gasto / presupuesto monthly a partir del cual el barrido borra toda la capa efímera (0,9 = 90 %)."
  type        = number
  default     = 0.9

  validation {
    condition     = var.sweeper_budget_kill_ratio > 0 && var.sweeper_budget_kill_ratio <= 2
    error_message = "Entre 0 (sin incluir) y 2 (el mismo rango que valida la app)."
  }
}

variable "sweeper_schedule" {
  description = "Expresión de EventBridge Scheduler del barrido: cada hora por defecto."
  type        = string
  default     = "rate(1 hour)"
}

variable "sweeper_lambda_zip" {
  description = "Paquete de la Lambda (uv run python services/cloud_sweeper/build_lambda.py). null = el que genera ese script en services/cloud_sweeper/build/."
  type        = string
  default     = null
}

variable "services_enabled" {
  description = "Fase 13.7: edge y retrieval en ECS Fargate detrás de un balanceador (services.tf). Cobra por hora: solo en sesiones efímeras."
  type        = bool
  default     = false
}

variable "services_client_cidr" {
  description = "Fase 13.7: IP pública de quien prueba con /32, la única que llega al balanceador. Se calcula al hacer el plan; sensitive para que no salga en él."
  type        = string
  default     = ""
  sensitive   = true
}

variable "edge_image" {
  description = "Fase 13.7: imagen aws- del edge en GHCR, por digest."
  type        = string
  default     = ""
}

variable "retrieval_image" {
  description = "Fase 13.7: imagen aws- del retrieval en GHCR, por digest."
  type        = string
  default     = ""
}

variable "collector_image" {
  description = "Fase 13.7: collector de OpenTelemetry (contrib) que va como sidecar, por digest. El mismo que en GCP (15.4)."
  type        = string
  default     = "ghcr.io/open-telemetry/opentelemetry-collector-releases/opentelemetry-collector-contrib:0.167.0@sha256:f563e1c93442c64c14b6922c9ec92ef611b74af509987e17014e685d64f2b8d0"

  validation {
    condition     = can(regex("@sha256:[0-9a-f]{64}$", var.collector_image))
    error_message = "collector_image debe ir fijada por digest."
  }
}

variable "agents_enabled" {
  description = "Fase 13.7, segunda parte: ticketing_api, servidores MCP, gateway y especialistas A2A (services_agents.tf). Exige services_enabled, vector_db_enabled y outbound_identity_enabled. Cobra por hora."
  type        = bool
  default     = false
}

variable "outbound_identity_enabled" {
  description = "Fase 13.7: activa en la cuenta los JWT que firma STS para servicios propios (GetWebIdentityToken). Activo desde la 13.7 (01-01-2027): forma parte de la capa base. Reactivarlo cambia las claves de firma."
  type        = bool
  default     = true
}

variable "ticketing_image" {
  description = "Fase 13.7: imagen aws- de ticketing_api en GHCR, por digest."
  type        = string
  default     = ""
}

variable "mcp_image" {
  description = "Fase 13.7: imagen aws- de los servidores MCP y su gateway en GHCR, por digest."
  type        = string
  default     = ""
}

variable "agents_image" {
  description = "Fase 13.7: imagen aws- de los especialistas A2A en GHCR, por digest."
  type        = string
  default     = ""
}

variable "agents_chat_model_id" {
  description = "Fase 13.7: modelo strong de los agentes (BEDROCK__CHAT_MODEL_ID). El plan Free excluye los Claude (13.4)."
  type        = string
  default     = "eu.amazon.nova-2-lite-v1:0"
}

variable "agents_cheap_model_id" {
  description = "Fase 13.7: modelo barato de los agentes (BEDROCK__CHEAP_CHAT_MODEL_ID)."
  type        = string
  default     = "eu.amazon.nova-lite-v1:0"
}
