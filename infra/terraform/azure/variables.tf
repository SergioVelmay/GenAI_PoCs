variable "subscription_id" {
  description = "Suscripción de Azure (az account show --query id -o tsv)."
  type        = string
}

variable "workspace" {
  # Fase 14 A: un estado por suscripción con `terraform workspace` (14 A con créditos en `creditos`,
  # la personal en `default`). Cada workspace tiene su `<workspace>.tfvars` completo (copia de la
  # plantilla) y este valor debe coincidir con el workspace seleccionado: así un `plan` con el
  # fichero de una suscripción y el estado de la otra falla antes de proponer borrar nada.
  description = "Workspace de Terraform al que pertenece este fichero de variables (terraform workspace show)."
  type        = string
  default     = "default"
  validation {
    condition     = can(regex("^[a-z0-9-]+$", var.workspace))
    error_message = "workspace: minúsculas, dígitos y guiones (como el nombre del workspace)."
  }
}

variable "location" {
  description = "Región de la UE con más modelos y cuota en Foundry."
  type        = string
  default     = "swedencentral"
  validation {
    # Debe tener abreviatura en local.region_abbr (convención de nombres CAF).
    condition     = contains(["swedencentral", "westeurope", "northeurope", "spaincentral", "francecentral"], var.location)
    error_message = "Región sin abreviatura CAF: añádela a local.region_abbr en main.tf."
  }
}

variable "instance" {
  description = "Número de instancia de la convención CAF (001, 002...). Cambiarlo recrea los recursos con nombre."
  type        = string
  default     = "001"
  validation {
    condition     = can(regex("^[0-9]{3}$", var.instance))
    error_message = "instance debe tener 3 dígitos (p. ej. 001)."
  }
}

variable "project" {
  type    = string
  default = "genaipocs"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "max_deliveries" {
  description = "Entregas antes de mandar el mensaje a la DLQ (MaxDeliveryCount)."
  type        = number
  default     = 5
}

variable "search_location" {
  description = "Región de AI Search. Sweden/West/North Europe y Germany West Central son de alta demanda y no admiten servicios nuevos; France Central sí (UE, con enriquecimiento, Semantic Ranker y agentic retrieval)."
  type        = string
  default     = "francecentral"
  validation {
    condition     = contains(["swedencentral", "westeurope", "northeurope", "spaincentral", "francecentral"], var.search_location)
    error_message = "Región sin abreviatura CAF: añádela a local.region_abbr en main.tf."
  }
}

variable "search_enabled" {
  description = "Crea AI Search. Basic tiene coste fijo (~70 €/mes): encenderlo solo en las sesiones de trabajo."
  type        = bool
  default     = false
}

variable "search_sku" {
  description = "free (0 €, sin identidad gestionada) o basic (~70 €/mes, identidad gestionada)."
  type        = string
  default     = "free"
  validation {
    condition     = contains(["free", "basic"], var.search_sku)
    error_message = "search_sku debe ser free o basic."
  }
}

variable "openai_resource_id" {
  description = "Id de un recurso de Foundry externo con el despliegue de embeddings. Se ignora si foundry_enabled = true."
  type        = string
  default     = null
}

variable "foundry_project_principal_id" {
  description = "Object id de la identidad de un proyecto de Foundry externo (carril A, fase 4). Se ignora si foundry_enabled = true."
  type        = string
  default     = null
}

# ---------- Fase 2: Azure AI Foundry (foundry.tf) ----------

variable "foundry_enabled" {
  description = "Crea la cuenta AI Services, el proyecto y los despliegues de modelos. Sin coste fijo (pago por token)."
  type        = bool
  default     = false
}

variable "foundry_deployment_sku" {
  description = "GlobalStandard (más cuota y modelos), DataZoneStandard (procesamiento dentro de la UE) o Standard (región)."
  type        = string
  # DataZoneStandard por defecto (S.6, RGPD cap. V): el procesamiento se queda en la UE. Es lo
  # que se midió en la 14 A; GlobalStandard da más cuota y modelos, pero procesa en cualquier región.
  default = "DataZoneStandard"
  validation {
    condition     = contains(["GlobalStandard", "DataZoneStandard", "Standard"], var.foundry_deployment_sku)
    error_message = "foundry_deployment_sku debe ser GlobalStandard, DataZoneStandard o Standard."
  }
}

variable "foundry_models" {
  # Capacidad = límite de TPM (en Standard no se paga, solo limita). Dimensionarla según la carga:
  # con un prompt de ~10 K tokens, 50 K TPM son ~5 peticiones/min (429 en el benchmark de caché).
  # LLM_GATEWAY__TOKENS_PER_MINUTE debe quedar por debajo, con margen.
  description = "Despliegues. `name` debe coincidir con AZURE_OPENAI__*_DEPLOYMENT; capacidad en miles de TPM."
  type = object({
    chat       = object({ name = string, model = string, version = string, capacity_k_tpm = number })
    cheap_chat = object({ name = string, model = string, version = string, capacity_k_tpm = number })
    embedding  = object({ name = string, model = string, version = string, capacity_k_tpm = number })
    judge      = object({ name = string, model = string, version = string, capacity_k_tpm = number })
  })
  default = {
    # 14 A.2: GPT-5.6 (los gpt-4.1 son Deprecated: sin cuota en suscripciones nuevas). Cuota Data
    # Zone por defecto: 1.100 K TPM por modelo (az cognitiveservices usage list).
    chat       = { name = "gpt-5.6-terra", model = "gpt-5.6-terra", version = "2026-07-09", capacity_k_tpm = 200 }
    cheap_chat = { name = "gpt-5.6-luna", model = "gpt-5.6-luna", version = "2026-07-09", capacity_k_tpm = 200 }
    embedding  = { name = "text-embedding-3-small", model = "text-embedding-3-small", version = "1", capacity_k_tpm = 50 }
    # Juez de evals (fase 5): distinto y más capaz que el generador; solo se usa en evals con coste.
    # Fuera del subconjunto del router (luna y terra), para no juzgarse a sí mismo.
    judge = { name = "gpt-5.6-sol", model = "gpt-5.6-sol", version = "2026-07-09", capacity_k_tpm = 100 }
  }
}

variable "foundry_memory_enabled" {
  description = "Memoria de Foundry (preview, pasada 7.P): rol de inferencia para el proyecto y output del almacén. El almacén lo crea scripts/provision_foundry_memory.py. Sin coste fijo."
  type        = bool
  default     = false
}

variable "foundry_memory_store" {
  description = "Nombre del almacén de memoria (FOUNDRY_MEMORY__STORE)."
  type        = string
  default     = "genaipocs-preferences"
}

variable "model_router_enabled" {
  description = "Despliega el router gestionado `model-router` (pasada 2.P). Requiere foundry_enabled."
  type        = bool
  default     = false
}

variable "model_router" {
  # Versión GA 2025-11-18 (retirada el 20-05-2027). Modo: balanced | quality | cost. El subconjunto
  # usa los valores exactos de la tabla de modelos del router; al menos dos, para que haya failover.
  description = "Despliegue del router. `name` debe coincidir con AZURE_OPENAI__ROUTER_DEPLOYMENT."
  type = object({
    name           = string
    version        = string
    mode           = string
    capacity_k_tpm = number
    models         = list(object({ name = string, version = string }))
  })
  default = {
    name           = "model-router"
    version        = "2025-11-18"
    mode           = "balanced"
    capacity_k_tpm = 50
    models = [
      { name = "gpt-5.6-luna", version = "2026-07-09" },
      { name = "gpt-5.6-terra", version = "2026-07-09" },
    ]
  }
  validation {
    condition     = contains(["balanced", "quality", "cost"], var.model_router.mode) && length(var.model_router.models) >= 2
    error_message = "model_router.mode debe ser balanced, quality o cost, con al menos dos modelos."
  }
}

variable "budget_limit_eur" {
  description = "Presupuesto mensual del grupo de recursos (solo avisa, no corta el gasto)."
  type        = number
  default     = 100
}

variable "base_budget_limit_eur" {
  # Fase 14 B.1: tope de la capa sin coste persistente (checkpoint S→13: 1 € por nube y periodo).
  # 0 = sin este presupuesto (la 14 A no lo tiene).
  description = "Presupuesto mensual de lo etiquetado layer=base en la suscripción (0 = no se crea)."
  type        = number
  default     = 0
  validation {
    condition     = var.base_budget_limit_eur >= 0
    error_message = "base_budget_limit_eur no puede ser negativo."
  }
}

variable "budget_alert_thresholds" {
  description = "Porcentajes de gasto real que envían alerta (además de la previsión al 100 %)."
  type        = list(number)
  default     = [50, 75, 100]
  validation {
    # Azure admite 5 notificaciones por presupuesto; una es la de previsión.
    condition     = length(var.budget_alert_thresholds) <= 4 && alltrue([for t in var.budget_alert_thresholds : t > 0 && t <= 1000])
    error_message = "Hasta 4 umbrales, entre 1 y 1000 (%)."
  }
}

variable "budget_email" {
  description = "Correo que recibe la alerta de presupuesto."
  type        = string
}

variable "budget_start_date" {
  description = "Primer día del mes en que empieza el presupuesto (RFC 3339)."
  type        = string
  default     = "2026-10-01T00:00:00Z"
}

variable "budget_time_grain" {
  # Monthly reinicia el contador por mes natural. Las ofertas con créditos mensuales que no empiezan
  # el día 1 (fase 14 A) se alinean mejor con BillingMonth (periodo de facturación), que Azure solo
  # admite en algunas ofertas: si el apply lo rechaza, se vuelve a Monthly.
  description = "Periodo del presupuesto: Monthly (mes natural) o BillingMonth (periodo de facturación)."
  type        = string
  default     = "Monthly"
  validation {
    condition     = contains(["Monthly", "BillingMonth"], var.budget_time_grain)
    error_message = "budget_time_grain debe ser Monthly o BillingMonth."
  }
}

# ---------- Fase 6.4: API Management como MCP Gateway ----------

variable "apim_enabled" {
  description = "Crea APIM. Tiene coste fijo (Developer ~50 $/mes): solo con confirmación."
  type        = bool
  default     = false
}

variable "apim_sku" {
  description = "Tier con soporte MCP: Developer_1 (sin SLA) o BasicV2_1/StandardV2_1."
  type        = string
  default     = "Developer_1"
  validation {
    condition     = !startswith(var.apim_sku, "Consumption")
    error_message = "El tier Consumption no admite servidores MCP."
  }
}

variable "mcp_server_base_urls" {
  description = "URL base HTTPS de cada servidor (catalog, ticketing, refunds); APIM añade /mcp."
  type        = map(string)
  default     = {}
  validation {
    condition     = alltrue([for k, v in var.mcp_server_base_urls : contains(["catalog", "ticketing", "refunds"], k) && startswith(v, "https://")])
    error_message = "Claves catalog|ticketing|refunds y URLs https://."
  }
}

variable "mcp_oidc_config_url" {
  description = "OpenID configuration de Entra ID: https://login.microsoftonline.com/<tenant>/v2.0/.well-known/openid-configuration."
  type        = string
  default     = ""
}

variable "mcp_audience_template" {
  description = "Igual que MCP__AUDIENCE_TEMPLATE: App ID URI de cada servidor en Entra ID."
  type        = string
  default     = "api://genaipocs-mcp/{server}"
}

# ---------- Pasada 6.P3: OAuth saliente (credential manager de APIM) ----------

variable "partner_enabled" {
  description = "API del partner en APIM con su authorization provider (3LO). Exige apim_enabled."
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

variable "partner_authorize_url" {
  description = "Endpoint de autorización del partner."
  type        = string
  default     = "https://partner.genaipocs.example/oauth/authorize"
}

variable "partner_token_url" {
  description = "Endpoint de token del partner."
  type        = string
  default     = "https://partner.genaipocs.example/oauth/token"
}

variable "partner_client_id" {
  description = "Cliente de Genaipocs en el partner."
  type        = string
  default     = ""
}

variable "partner_client_secret" {
  description = "Secreto del cliente en el partner (write-only: no queda en el estado)."
  type        = string
  default     = null
  sensitive   = true
  ephemeral   = true
}

variable "partner_credentials_version" {
  description = "Incrementar para rotar el secreto del partner."
  type        = number
  default     = 1
}

# ---------- Pasada 6.P1: API Center como registro MCP ----------

variable "api_center_enabled" {
  description = "Crea API Center (plan Free, 0 $) con un servidor MCP por URL de mcp_server_base_urls."
  type        = bool
  default     = false
}

variable "content_safety_enabled" {
  description = "Fase 8.4: crea Azure AI Content Safety para el harness."
  type        = bool
  default     = false
}

variable "content_safety_sku" {
  description = "F0 (gratuito, cuota limitada) o S0 (pago por uso)."
  type        = string
  default     = "F0"
}

variable "language_enabled" {
  description = "Pasada 8.P3: crea Azure Language (TextAnalytics) para el detector de PII del harness."
  type        = bool
  default     = false
}

variable "language_sku" {
  description = "F0 (5.000 registros de texto al mes, sin excedentes: corta con 429) o S (pago por uso)."
  type        = string
  default     = "F0"

  validation {
    condition     = contains(["F0", "S"], var.language_sku)
    error_message = "language_sku debe ser F0 o S."
  }
}

variable "document_parsing_enabled" {
  description = "Pasada 3.P3: crea Document Intelligence (FormRecognizer) para el parser prebuilt-layout del indexer."
  type        = bool
  default     = false
}

variable "document_intelligence_sku" {
  description = "F0 (500 páginas al mes, solo las dos primeras de cada documento) o S0 (~10 $ por 1.000 páginas de layout)."
  type        = string
  default     = "F0"

  validation {
    condition     = contains(["F0", "S0"], var.document_intelligence_sku)
    error_message = "document_intelligence_sku debe ser F0 o S0."
  }
}

variable "document_events_enabled" {
  description = "Pasada 3.P5: contenedor documents con avisos Event Grid (CloudEvents) -> cola del indexer (~0 $: 100.000 operaciones al mes gratis)."
  type        = bool
  default     = false
}

variable "event_log_enabled" {
  description = "Pasada 3.P7: Event Hubs Standard (Kafka en 9093, sin SAS) para el log del indexer. ~22 $/mes con 1 unidad: efímero."
  type        = bool
  default     = false
}

variable "queue_workers_enabled" {
  description = "Agentes en Container Apps (10.6 y 14 B): workers de triaje y de casos con autoescalado KEDA por cola, y los tres especialistas A2A. Exige container_apps_enabled, vector_db_enabled, mcp_apps_enabled (ticketing_api) y a2a_identity_enabled. Cada caso llama al modelo (coste)."
  type        = bool
  default     = false
}

variable "a2a_identity_enabled" {
  description = "Identidad asignada por el usuario del orquestador (sin coste, capa base): con ella pide los tokens de los especialistas A2A. Su object ID va a a2a_orchestrator_principal_id de azure-identity."
  type        = bool
  default     = false
}

variable "agents_conversation_budget_eur" {
  description = "GUARDRAILS__CONVERSATION_BUDGET_EUR de los agentes desplegados: tope de euros por caso (LLM06)."
  type        = number
  default     = 0.05
  validation {
    condition     = var.agents_conversation_budget_eur > 0
    error_message = "Un tope mayor que 0."
  }
}

variable "orchestrator_queues_enabled" {
  description = "14 A.7: colas del flujo asíncrono del orquestador (support.emails, case.triaged.* y case.outcomes) sin los workers de Container Apps. Coste por operación."
  type        = bool
  default     = false
}

variable "queue_worker_image" {
  description = "Imagen del orquestador (services/orchestrator/Dockerfile) en un registro accesible (fase 14)."
  type        = string
  default     = ""
}

variable "queue_worker_max_replicas" {
  description = "Techo de réplicas de cada worker: el que permiten la cuota TPM del modelo (scripts/capacity_plan.py) y las 50 conexiones de un PostgreSQL B1ms."
  type        = number
  default     = 2
}

variable "queue_worker_messages_per_replica" {
  description = "messageCount de KEDA: mensajes en cada cola por réplica antes de añadir otra."
  type        = number
  default     = 8
}

# ---------- 14 B.5: servicios en Container Apps (container_apps.tf) ----------

variable "container_apps_enabled" {
  description = "14 B.5: edge_api y retrieval en Container Apps (escala a cero) en una VNet con service endpoint a Cosmos DB. Exige cosmos_enabled y foundry_enabled. Efímero: el balanceador del entorno cobra mientras existe."
  type        = bool
  default     = false
}

variable "container_images" {
  description = "Imágenes de los servicios (GHCR, públicas), fijadas por digest: ghcr.io/<owner>/genaipocs-edge-api@sha256:..."
  type = object({
    edge_api      = string
    retrieval     = string
    ticketing_api = optional(string, "") # 14 B.8b
    mcp_servers   = optional(string, "") # 14 B.8b: los tres servidores y el gateway.
  })
  default = { edge_api = "", retrieval = "" }
}

variable "container_apps_vnet_cidr" {
  description = "Espacio de la VNet de Container Apps; la subred del entorno es su primer /27."
  type        = string
  default     = "10.40.0.0/24"
  validation {
    condition     = can(cidrhost(var.container_apps_vnet_cidr, 0)) && tonumber(split("/", var.container_apps_vnet_cidr)[1]) <= 27
    error_message = "Un CIDR con máscara /27 o más amplia (p. ej. 10.40.0.0/24)."
  }
}

variable "container_apps_allowed_cidrs" {
  description = "IPs que pueden llamar a los servicios (restricción de la ingress). Vacío = abiertos a internet; hasta Front Door + WAF (14 B.9), solo la de quien prueba."
  type        = list(string)
  default     = []
  validation {
    condition     = alltrue([for cidr in var.container_apps_allowed_cidrs : can(cidrhost(cidr, 0)) && cidr != "0.0.0.0/0"])
    error_message = "CIDRs válidos (203.0.113.7/32), nunca 0.0.0.0/0: para abrir, lista vacía."
  }
}

variable "container_apps_max_replicas" {
  description = "Techo de réplicas por servicio (escala por peticiones concurrentes; mínimo 0)."
  type        = number
  default     = 2
}

# ---------- 14 B.8b: ticketing_api y MCP en Container Apps ----------

variable "mcp_apps_enabled" {
  description = "14 B.8b: ticketing_api, los tres servidores MCP y el gateway en Container Apps. Exige container_apps_enabled, vector_db_enabled y la identidad del gateway. Efímero."
  type        = bool
  default     = false
}

variable "mcp_gateway_identity_enabled" {
  description = "Identidad asignada por el usuario del gateway MCP (sin coste, capa base): su token es la credencial del OBO. Su object ID va a gateway_federated_principal_id de azure-identity."
  type        = bool
  default     = false
}

variable "mcp_gateway_client_id" {
  description = "Client ID de la App Registration del gateway (output gateway_client_id de azure-identity)."
  type        = string
  default     = ""
}

variable "mcp_demo_customer_id" {
  description = "Cliente de Genaipocs de quien despliega: vínculo de su oid de Entra en MCP__IDENTITY_LINKS (cus_0000001)."
  type        = string
  default     = ""
  validation {
    condition     = var.mcp_demo_customer_id == "" || can(regex("^cus_[0-9]+$", var.mcp_demo_customer_id))
    error_message = "Un ID de cliente: cus_0000001."
  }
}

variable "mcp_min_replicas" {
  description = "Réplicas mínimas de ticketing_api, los MCP y su gateway: 0 (escala a cero; primera respuesta a los 181 s, medido el 01-01-2027) o 1 (sin arranque en frío en cadena). Con 1, las cinco réplicas cuestan 0,11 €/h en reposo y 0,37 €/h como máximo, tras ~13 h gratis al mes."
  type        = number
  default     = 0
  validation {
    condition     = contains([0, 1], var.mcp_min_replicas)
    error_message = "0 o 1."
  }
}

variable "edge_answer_mode" {
  description = "EDGE__ANSWER_MODE del edge desplegado: extractive (sin modelo, coste 0), llm-extractive o generative (streaming, coste por token)."
  type        = string
  default     = "extractive"
  validation {
    condition     = contains(["extractive", "llm-extractive", "generative"], var.edge_answer_mode)
    error_message = "extractive, llm-extractive o generative."
  }
}

variable "otel_collector_image" {
  description = "Imagen del collector sidecar (misma versión que docker-compose; réplica de GHCR para no depender del límite de descargas anónimas de Docker Hub)."
  type        = string
  default     = "ghcr.io/open-telemetry/opentelemetry-collector-releases/opentelemetry-collector-contrib:0.167.0"
}

# ---------- Fase 11.7: observabilidad (observability.tf) ----------

variable "observability_enabled" {
  description = "Crea Log Analytics, Application Insights, el grupo de acciones y las alertas. Pago por GB ingerido."
  type        = bool
  default     = false
}

variable "foundry_tracing_enabled" {
  description = "Foundry Tracing (14 A.8): conecta el proyecto de Foundry con Application Insights (requiere observability_enabled y foundry_enabled)."
  type        = bool
  default     = false
}

variable "appinsights_local_auth_enabled" {
  description = "Permite escribir en Application Insights con la clave de instrumentación además de Entra ID. Solo para pruebas (14 A.9, Foundry Tracing): por defecto, solo Entra ID."
  type        = bool
  default     = false
}

variable "observability_daily_cap_gb" {
  description = "Tope diario de ingesta (GB) en Log Analytics y Application Insights: freno ante un bucle."
  type        = number
  default     = 0.5
}

variable "log_alerts_enabled" {
  description = "14 B.2: alertas de log (consultas programadas) de observability.tf. Cobran por evaluación aunque no haya datos (~0,46 €/mes por regla a PT15M), así que van apagadas por defecto y se encienden solo en las sesiones con tráfico. Necesita observability_enabled."
  type        = bool
  default     = false
}

variable "log_alert_evaluation_frequency" {
  description = "Frecuencia de evaluación de las alertas de log (cobran por evaluación): PT15M = 0,46 €/mes por regla, PT5M = 1,37 € (precios de Azure en euros, 13-12-2026). Como mucho la ventana más corta (PT15M)."
  type        = string
  default     = "PT15M"

  validation {
    condition     = contains(["PT5M", "PT10M", "PT15M"], var.log_alert_evaluation_frequency)
    error_message = "PT5M, PT10M o PT15M: la alerta de coste mira una ventana de 15 min."
  }
}

variable "llm_daily_budget_eur" {
  description = "Presupuesto diario de modelos en euros (domain/slo.py COST_BUDGET): base de la alerta de coste."
  type        = number
  default     = 20
}

# ---------- Pasada 9.P3: espera humana con SLA (case_review.tf) ----------

variable "case_review_enabled" {
  description = "Colas de revisión y Durable Functions en Flex Consumption desde case.outcomes (~0 € en reposo)."
  type        = bool
  default     = false
}

variable "review_sla_seconds" {
  description = "Plazo para decidir un caso pendiente; al vencer, el dominio lo escala (12 h, como en AWS y GCP)."
  type        = number
  default     = 43200

  validation {
    # El mínimo de 60 s lo exige también la app (review_functions.orchestration.case_to_review).
    condition     = var.review_sla_seconds >= 60 && var.review_sla_seconds <= 2592000
    error_message = "Entre 1 minuto y 30 días (el mismo rango que en AWS y GCP)."
  }
}

variable "case_review_entra_client_id" {
  description = "14 B.7: client ID de genaipocs-case-review (output case_review_client_id de azure-identity). Con valor, Entra ID delante de decide (autenticación de App Service) en lugar de la clave de función; vacío, la clave."
  type        = string
  default     = ""

  validation {
    condition     = var.case_review_entra_client_id == "" || can(regex("^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", var.case_review_entra_client_id))
    error_message = "Un client ID de Entra (GUID en minúsculas) o vacío."
  }
}

# ---------- Fase 14 A.9: red de seguridad de costes (sweeper.tf y etiquetas de main.tf) ----------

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
  description = "Function App del barrido (Flex Consumption, cada hora) con un rol propio de leer y borrar en el grupo (~0 € en reposo)."
  type        = bool
  default     = false
}

variable "sweeper_apply" {
  description = "false = simulacro (solo deja en el log lo que borraría); true = borra."
  type        = bool
  default     = false
}

variable "sweeper_budget_kill_ratio" {
  description = "Gasto / presupuesto del grupo a partir del cual el barrido borra toda la capa efímera (0,9 = 90 %)."
  type        = number
  default     = 0.9

  validation {
    condition     = var.sweeper_budget_kill_ratio > 0 && var.sweeper_budget_kill_ratio <= 2
    error_message = "Entre 0 (sin incluir) y 2 (el mismo rango que valida la app)."
  }
}

variable "sweeper_schedule" {
  description = "Expresión NCRONTAB (con segundos) del barrido: cada hora por defecto."
  type        = string
  default     = "0 0 * * * *"
}

# ---------- Pasada 12.P4: MLflow gestionado en Azure ML (llmops.tf) ----------

variable "llmops_enabled" {
  description = "Crea el workspace de Azure ML (Basic, sin cómputo) con su Storage, Key Vault y App Insights (~0 € en reposo)."
  type        = bool
  default     = false
}

# ---------- Pasada 12.P5: evaluación continua de Foundry (online_eval.tf) ----------

variable "online_eval_enabled" {
  description = "Foundry User para la identidad del proyecto (la regla la crea provision_foundry_online_eval.py). Pago por evaluación."
  type        = bool
  default     = false
}

variable "vector_db_enabled" {
  description = "Pasada 4.P3: PostgreSQL Flexible Server (B1ms, ~13 $/mes + disco) solo con Entra ID, con pgvector y pg_diskann para PgRetrieval. Efímero."
  type        = bool
  default     = false
}

variable "vector_db_sku" {
  description = "Pasada 4.P3: SKU del servidor. Si pg_diskann no está en Burstable, GP_Standard_D2ds_v5 (~0,17 $/h)."
  type        = string
  default     = "B_Standard_B1ms"
}

variable "vector_db_location" {
  description = "Pasada 4.P3 (14 A.5): región del servidor; vacío = la del grupo. Swedencentral daba RegionalAllocationFailed en B1ms (08-12-2026)."
  type        = string
  default     = ""
  validation {
    condition     = var.vector_db_location == "" || contains(["swedencentral", "westeurope", "northeurope", "spaincentral", "francecentral"], var.vector_db_location)
    error_message = "Región sin abreviatura CAF: añádela a local.region_abbr en main.tf."
  }
}

variable "client_cidrs" {
  description = "14 B.8b: redes de quien despliega, con nombre (casa, movil). Se suman a las variables de IPs de cada servicio en PostgreSQL, Cosmos DB, AI Search y la ingress de Container Apps; el nombre se ve en PostgreSQL y en Container Apps (los otros dos solo admiten la IP)."
  type        = map(string)
  default     = {}
  validation {
    condition     = alltrue([for name, cidr in var.client_cidrs : can(regex("^[a-z][a-z0-9-]{0,30}$", name)) && can(cidrhost(cidr, 0)) && cidr != "0.0.0.0/0"])
    error_message = "client_cidrs: nombre en minúsculas y sin tildes (casa, movil) y su IP con máscara (203.0.113.7/32), nunca 0.0.0.0/0."
  }
}

variable "vector_db_client_cidr" {
  description = "Pasada 4.P3: tu IP pública con máscara (203.0.113.7/32), la única con regla de firewall mientras no haya red privada (fase 14)."
  type        = string
  default     = ""
}

variable "vector_db_extra_client_cidrs" {
  description = "14 B.8a: otras IPs de quien despliega (casa y móvil) con regla de firewall en PostgreSQL, además de vector_db_client_cidr."
  type        = list(string)
  default     = []
  validation {
    condition     = alltrue([for cidr in var.vector_db_extra_client_cidrs : can(cidrhost(cidr, 0)) && cidr != "0.0.0.0/0"])
    error_message = "vector_db_extra_client_cidrs: IPs con máscara (203.0.113.7/32), nunca 0.0.0.0/0."
  }
}

variable "vector_db_vector_index" {
  description = "14 B.8a: POSTGRES__VECTOR_INDEX del retrieval desplegado (hnsw de la migración o diskann de scripts/provision_vector_index.py)."
  type        = string
  default     = "diskann"
  validation {
    condition     = contains(["hnsw", "diskann"], var.vector_db_vector_index)
    error_message = "vector_db_vector_index: hnsw o diskann."
  }
}

variable "search_allowed_cidrs" {
  description = "14 B.8a: IPs que llegan a AI Search por su endpoint público (quien despliega). Vacío = público sin lista (lo anterior); el retrieval de Container Apps entra por el private endpoint."
  type        = list(string)
  default     = []
  validation {
    condition     = alltrue([for cidr in var.search_allowed_cidrs : can(cidrhost(cidr, 0)) && cidr != "0.0.0.0/0"])
    error_message = "search_allowed_cidrs: IPs con máscara (203.0.113.7/32), nunca 0.0.0.0/0."
  }
}

variable "vector_db_admin_principal_name" {
  description = "Pasada 4.P3: UPN (correo) de quien despliega; administrador de Entra ID del servidor y POSTGRES__USER mientras pruebas."
  type        = string
  default     = ""
}

variable "cosmos_enabled" {
  description = "Pasada 4.P5: Cosmos DB for NoSQL serverless (pago por RU, sin coste fijo) solo con Entra ID, con el contenedor de CosmosRetrieval. Efímero."
  type        = bool
  default     = false
}

variable "cosmos_free_tier" {
  description = "14 B.4: capa gratuita de Cosmos DB (1000 RU/s y 25 GB para siempre, una cuenta por suscripción). Aprovisionada con 1000 RU/s en el contenedor (el índice vectorial no admite throughput compartido); false = serverless (pago por RU, lo de la 14 A). Cambiarlo recrea la cuenta."
  type        = bool
  default     = false
}

variable "cosmos_client_cidr" {
  description = "Pasada 4.P5: tu IP pública con máscara (203.0.113.7/32), la única en el ip_range_filter de la cuenta mientras no haya red privada (fase 14)."
  type        = string
  default     = ""
}

variable "cosmos_extra_client_cidrs" {
  description = "14 B.5: otras IPs de quien despliega (otra red, p. ej. casa y móvil) que se suman a cosmos_client_cidr en el ip_range_filter."
  type        = list(string)
  default     = []
  validation {
    condition     = alltrue([for cidr in var.cosmos_extra_client_cidrs : can(cidrhost(cidr, 0)) && cidr != "0.0.0.0/0"])
    error_message = "CIDRs válidos con máscara (203.0.113.7/32), nunca 0.0.0.0/0."
  }
}

variable "cosmos_full_text_preview" {
  description = "Pasada 4.P5: capability EnableNoSQLFullTextSearchPreviewFeatures (full-text en es-ES, preview). Sin ella, solo el inglés es GA."
  type        = bool
  default     = true
}

variable "cosmos_database" {
  description = "Pasada 4.P5: base de datos (COSMOS__DATABASE)."
  type        = string
  default     = "genaipocs"
}

variable "cosmos_container" {
  description = "Pasada 4.P5: contenedor de los chunks (COSMOS__CONTAINER)."
  type        = string
  default     = "knowledge"
}

variable "cosmos_data_principal_ids" {
  description = "Pasada 4.P5: object ids de Entra ID que, además de quien despliega, leen y escriben ítems (identidades de las aplicaciones en la fase 14)."
  type        = list(string)
  default     = []
}

# ---------- Fase 14 A.11: configuración y secretos (app_config.tf) ----------

variable "app_config_enabled" {
  description = "14 A.11: App Configuration (Free) + Key Vault en modo RBAC, con las claves del entorno publicadas desde Terraform. ~0 € en reposo (capa base)."
  type        = bool
  default     = false
}

variable "app_config_sku" {
  description = "14 A.11: SKU de App Configuration. free (1 por suscripción, 1000 peticiones al día, sin SLA) o standard (~1,1 €/día, réplicas y soft delete)."
  type        = string
  default     = "free"
  validation {
    condition     = contains(["free", "developer", "standard", "premium"], var.app_config_sku)
    error_message = "app_config_sku: free, developer, standard o premium."
  }
}

variable "app_config_label" {
  description = "14 A.11: etiqueta de las claves que publica Terraform. Vacía = sin etiqueta (el valor del entorno); las etiquetas son para variantes."
  type        = string
  default     = ""
}

variable "app_config_values" {
  description = "14 A.11: claves de la aplicación que no salen de la infraestructura (\"AZURE_SEARCH:INDEX_NAME\" = \"knowledge\"). Pisan a las de la infraestructura. Nada secreto: para eso, app_config_secret_refs."
  type        = map(string)
  default     = {}
  validation {
    condition     = alltrue([for k in keys(var.app_config_values) : can(regex("^[A-Z][A-Z0-9_]*(:[A-Z][A-Z0-9_]*)*$", k))])
    error_message = "Las claves van en mayúsculas con \":\" entre niveles (AZURE_SEARCH:INDEX_NAME), como la variable de entorno con \"__\"."
  }
}

variable "app_config_secret_refs" {
  description = "14 A.11: clave de App Configuration => nombre del secreto en Key Vault (\"LANGFUSE:SECRET_KEY\" = \"langfuse-secret-key\"). El valor se escribe con az keyvault secret set, nunca en Terraform."
  type        = map(string)
  default     = {}
  validation {
    condition = alltrue([
      for k, v in var.app_config_secret_refs :
      can(regex("^[A-Z][A-Z0-9_]*(:[A-Z][A-Z0-9_]*)*$", k)) && can(regex("^[0-9A-Za-z-]{1,127}$", v))
    ])
    error_message = "Clave como AZURE_SEARCH:API_KEY y nombre de secreto con letras, dígitos y guiones."
  }
}

variable "azureml_shared_observability" {
  description = "14 A.11.4: el workspace de Azure ML usa el App Insights principal (si observability_enabled) en lugar de uno propio con su Log Analytics. Cambiarlo con el workspace creado lo reemplaza (se pierde el historial de MLflow)."
  type        = bool
  default     = true
}
