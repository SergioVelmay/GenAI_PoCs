variable "project_id" {
  description = "Proyecto de GCP (gcloud config get-value project). Se crea con gcloud y se vincula a la facturación antes del primer apply (15.1)."
  type        = string
}

variable "billing_account" {
  description = "Cuenta de facturación (gcloud billing accounts list): XXXXXX-XXXXXX-XXXXXX."
  type        = string

  validation {
    condition     = can(regex("^[0-9A-F]{6}-[0-9A-F]{6}-[0-9A-F]{6}$", var.billing_account))
    error_message = "Formato XXXXXX-XXXXXX-XXXXXX (hexadecimal en mayúsculas)."
  }
}

variable "region" {
  description = "Región de los recursos: RAG Engine es GA en europe-west4 (fase 3.G3)."
  type        = string
  default     = "europe-west4"
}

variable "project" {
  type    = string
  default = "genaipocs"
}

variable "environment" {
  type    = string
  default = "dev"

  # "<project>-<environment>-github" es el ID del pool de federación (4–32 caracteres) y
  # "<project>-<environment>-app", el de la cuenta de servicio (6–30).
  validation {
    condition     = length("${var.project}-${var.environment}-github") <= 32
    error_message = "project + environment demasiado largos para los IDs de GCP (máx. 32 con -github)."
  }
}

variable "services" {
  description = "APIs que se habilitan en el proyecto. En GCP todas vienen apagadas: sin esto, SERVICE_DISABLED."
  type        = set(string)
  default = [
    # Cimientos (0.G): identidad, facturación, IAM y federación de la CI.
    "billingbudgets.googleapis.com",
    "cloudbilling.googleapis.com", # 15.5: gcp-bootstrap concede roles en la cuenta de facturación
    "cloudresourcemanager.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "serviceusage.googleapis.com",
    "sts.googleapis.com",
    # Pasada GCP (2.G–12.G): habilitar una API es gratis; se paga el uso.
    "agentidentity.googleapis.com",
    "agentregistry.googleapis.com",
    "alloydb.googleapis.com", # 4.P3: carril B sobre PostgreSQL (el clúster, solo con vector_db_enabled)
    "aiplatform.googleapis.com",
    "apigee.googleapis.com",
    "cloudtrace.googleapis.com",
    "compute.googleapis.com",
    "discoveryengine.googleapis.com",
    "dlp.googleapis.com",
    "documentai.googleapis.com", # 3.P3: Layout Parser del indexer
    "firestore.googleapis.com",  # 15.3: base vectorial sin coste (la base, con firestore_enabled)
    "eventarc.googleapis.com",
    "identitytoolkit.googleapis.com",
    "logging.googleapis.com",
    "managedkafka.googleapis.com", # 3.P7: log tipo Kafka (el clúster, solo con event_log_enabled)
    "memorystore.googleapis.com",
    "modelarmor.googleapis.com",
    "monitoring.googleapis.com",
    "networkconnectivity.googleapis.com",
    "networkservices.googleapis.com",
    "parametermanager.googleapis.com",
    "pubsub.googleapis.com",
    "run.googleapis.com",
    "secretmanager.googleapis.com",
    "storage.googleapis.com",
    "telemetry.googleapis.com", # 11.G1: OTLP de trazas y logs (collector-gcp.yaml)
    "vectorsearch.googleapis.com",
    "workflows.googleapis.com",
    # 15.2: barrido de costes en Cloud Run functions (inventario, construcción desde fuente y
    # disparo programado).
    "artifactregistry.googleapis.com",
    "cloudasset.googleapis.com",
    "cloudbuild.googleapis.com",
    "cloudfunctions.googleapis.com",
    "cloudscheduler.googleapis.com",
  ]
}

# ---------- Firestore como base vectorial (firestore.tf, 15.3) ----------

variable "firestore_enabled" {
  description = "Crea la base (default) de Firestore con el índice vectorial (capa base, coste 0 en la capa gratuita). Apagado en la CI."
  type        = bool
  default     = false
}

# ---------- Barrido de costes (sweeper.tf, 15.2) ----------

variable "sweeper_enabled" {
  description = "Despliega el barrido en Cloud Run functions (capa base, coste 0 en la capa gratuita). Apagado en la CI."
  type        = bool
  default     = false
}

variable "sweeper_apply" {
  description = "Borra de verdad (SWEEPER__APPLY). Por defecto, simulacro: solo informa en los logs."
  type        = bool
  default     = false
}

variable "sweeper_kill_ratio" {
  description = "Gasto / presupuesto de la fase a partir del cual cae toda la capa efímera."
  type        = number
  default     = 0.9

  validation {
    condition     = var.sweeper_kill_ratio > 0 && var.sweeper_kill_ratio <= 2
    error_message = "sweeper_kill_ratio debe estar en (0, 2], como SWEEPER__KILL_RATIO."
  }
}

variable "sweeper_schedule" {
  description = "Cron (UTC) de la pasada que borra lo caducado."
  type        = string
  default     = "0 * * * *"
}

# ---------- Cola de indexación (pubsub.tf) ----------

variable "max_deliveries" {
  description = "Entregas antes de mandar el mensaje al dead-letter topic (max_delivery_attempts)."
  type        = number
  default     = 5

  validation {
    condition     = var.max_deliveries >= 5 && var.max_deliveries <= 100
    error_message = "Pub/Sub admite de 5 a 100 entregas."
  }
}

# ---------- Carril B: Agent Retrieval (vector_search.tf) ----------

variable "vector_search_enabled" {
  description = "Crea la colección de Agent Retrieval (con coste por uso). Efímera: true durante la sesión."
  type        = bool
  default     = false
}

variable "vector_search_collection" {
  description = "GCP_VECTOR_SEARCH__COLLECTION (RFC1035: minúsculas, dígitos y guiones)."
  type        = string
  default     = "knowledge"
}

variable "embedding_dimensions" {
  description = "Dimensiones del embedding (las mismas en las tres nubes)."
  type        = number
  default     = 1024
}

# ---------- Carril A: RAG Engine (lane_a.tf) ----------

variable "rag_engine_enabled" {
  description = "RAG Engine en nivel Basic (Spanner por horas) y sus corpus. false = Unprovisioned: borra los datos y para la facturación."
  type        = bool
  default     = false
}

variable "rag_embedding_model" {
  description = "Modelo de embeddings de los corpus de RAG Engine (el mismo que el carril B; verificar que RAG Engine lo admite en la región)."
  type        = string
  default     = "gemini-embedding-001"
}

# ---------- Carril A: Agent Search (agent_search.tf) ----------

variable "agent_search_enabled" {
  description = "Data store, esquema y motor de Agent Search (antes Vertex AI Search). Pago por consulta, sin coste por hora; false = borra el índice."
  type        = bool
  default     = false
}

variable "gemini_location" {
  description = "GEMINI__LOCATION: ubicación de Gemini (eu por defecto desde la S.6: residencia en la UE; global, la más barata). Abre su host en el egress del agente."
  type        = string
  default     = "eu"

  validation {
    condition     = contains(["global", "eu", "us"], var.gemini_location)
    error_message = "gemini_location debe ser global, eu o us (multirregiones de Gemini)."
  }
}

variable "agent_search_location" {
  description = "GCP_AGENT_SEARCH__LOCATION: multirregión de Agent Search (global, us o eu)."
  type        = string
  default     = "eu"

  validation {
    condition     = contains(["global", "us", "eu"], var.agent_search_location)
    error_message = "Agent Search solo admite las ubicaciones global, us y eu."
  }
}

# ---------- MCP Gateway (mcp_gateway.tf) ----------

variable "identity_platform_enabled" {
  description = "Identity Platform como IdP de los clientes (6.G2). Gratis hasta 50 000 MAU, pero activarlo NO se deshace: false hasta la validación."
  type        = bool
  default     = false
}

variable "identity_platform_authorized_domains" {
  description = "Dominios autorizados para las redirecciones OAuth de Identity Platform."
  type        = list(string)
  default     = ["localhost"]
}

variable "mcp_server_urls" {
  description = "URL HTTPS de cada servidor MCP (Cloud Run, fase 15): catalog, ticketing y refunds."
  type        = map(string)
  default     = {}

  validation {
    condition     = alltrue([for k, v in var.mcp_server_urls : contains(["catalog", "ticketing", "refunds"], k) && startswith(v, "https://")])
    error_message = "Claves catalog, ticketing o refunds y URLs https://."
  }
}

variable "agent_gateway_enabled" {
  description = "Agent Gateway + servicios de Agent Registry (6.G3). Limited Preview para Cloud Run; true solo durante la validación."
  type        = bool
  default     = false
}

variable "agent_gateway_region" {
  description = "Región del gateway y del registro: los gateways de salida con MCP propios solo están en us-central1 y europe-west1 (no en europe-west4)."
  type        = string
  default     = "europe-west1"

  validation {
    condition     = contains(["us-central1", "europe-west1"], var.agent_gateway_region)
    error_message = "Agent Gateway con MCP propios: us-central1 o europe-west1."
  }
}

variable "apigee_enabled" {
  description = "Organización de evaluación de Apigee con un proxy por servidor MCP (6.G3). Gratis 60 días; tarda ~1 h en crearse."
  type        = bool
  default     = false
}

variable "apigee_hostnames" {
  description = "Hostnames del grupo de entornos de Apigee (cabecera Host con la que llegan las peticiones)."
  type        = list(string)
  default     = ["mcp.genaipocs.internal"]
}

variable "apigee_bundle_dir" {
  description = "Carpeta con los bundles generados por `python -m genaipocs_mcp.apigee` (relativa al módulo)."
  type        = string
  default     = "../../../.tmp/apigee"
}

# ---------- Agente en Agent Runtime (agent_platform.tf, 7.G4) ----------

variable "agent_platform_enabled" {
  description = "Motor standalone con Sessions + Memory Bank (pago por uso, sin coste por hora) y, si hay imagen, el agente en Agent Runtime."
  type        = bool
  default     = false
}

variable "agent_platform_runtime_image" {
  description = "Imagen del agente en Artifact Registry (fase 15). Vacío = sin Agent Runtime con contenedor."
  type        = string
  default     = ""

  validation {
    condition     = var.agent_platform_runtime_image == "" || can(regex("^[a-z0-9-]+-docker\\.pkg\\.dev/", var.agent_platform_runtime_image))
    error_message = "Agent Runtime solo ejecuta imágenes de Artifact Registry (<región>-docker.pkg.dev/...)."
  }
}

variable "agent_platform_max_instances" {
  description = "Tope de instancias del agente (el mínimo es 0: escala a cero)."
  type        = number
  default     = 2

  validation {
    condition     = var.agent_platform_max_instances >= 1 && var.agent_platform_max_instances <= 10
    error_message = "Entre 1 y 10 (el servicio admite hasta 1000; aquí es una PoC)."
  }
}

variable "agent_platform_memory_ttl_days" {
  description = "Caducidad de las memorias de Memory Bank (días), como event_expiry_duration de AgentCore."
  type        = number
  default     = 30

  validation {
    condition     = var.agent_platform_memory_ttl_days >= 1 && var.agent_platform_memory_ttl_days <= 365
    error_message = "Entre 1 y 365 días."
  }
}

variable "agent_platform_invokers" {
  description = "Quién puede invocar al agente (reasoningEngines.query): la cuenta de servicio del backend, nunca clientes finales."
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for m in var.agent_platform_invokers : startswith(m, "serviceAccount:") || startswith(m, "user:") || startswith(m, "group:")])
    error_message = "serviceAccount:, user: o group: (para probar desde local)."
  }
}

variable "organization_id" {
  description = "ID numérico de la organización del proyecto (Agent Identity usa org-<id> como dominio de confianza). Vacío = proyecto sin organización (proj-<número>)."
  type        = string
  default     = ""

  validation {
    condition     = can(regex("^[0-9]*$", var.organization_id))
    error_message = "Solo dígitos (gcloud projects describe <proyecto> --format='value(parent.id)')."
  }
}

variable "agent_platform_mcp_tools" {
  description = "Tools MCP permitidas al agente por servidor en la política de acceso (vacío = todas las del contrato)."
  type        = map(list(string))
  default     = {}
}

variable "agent_platform_egress_hosts" {
  description = "Hosts sin registrar en Agent Registry a los que puede salir el agente, además de Gemini, Memory Bank y la telemetría."
  type        = list(string)
  default     = []
}

# ---------- Guardrails (model_armor.tf, 8.G3) ----------

variable "a2a_enabled" {
  description = "Especialistas A2A en Cloud Run (9.G4): pago por petición y escala a cero. Necesita a2a_image."
  type        = bool
  default     = false
}

variable "a2a_image" {
  description = "Imagen común de los especialistas: ghcr.io/<owner>/genaipocs-agents@sha256:<digest> (variante gcp-). Vacío = sin servicios."
  type        = string
  default     = ""

  validation {
    condition     = var.a2a_image == "" || can(regex("^ghcr\\.io/[a-z0-9-]+/genaipocs-agents(:[a-z0-9.-]+)?@sha256:[0-9a-f]{64}$", var.a2a_image))
    error_message = "a2a_image debe ser la imagen de GHCR fijada por digest (…@sha256:<64 hex>)."
  }
}

variable "a2a_specialists" {
  description = "Especialistas que se despliegan. refunds y creative necesitan PostgreSQL (aprobaciones); knowledge, solo Firestore."
  type        = set(string)
  default     = ["refunds", "creative", "knowledge"]

  validation {
    condition     = length(setsubtract(var.a2a_specialists, ["refunds", "creative", "knowledge"])) == 0
    error_message = "Especialistas válidos: refunds, creative y knowledge."
  }
}

variable "a2a_conversation_budget_eur" {
  description = "Tope de gasto en LLM por caso, en euros (GUARDRAILS__CONVERSATION_BUDGET_EUR)."
  type        = number
  default     = 0.05

  validation {
    condition     = var.a2a_conversation_budget_eur > 0 && var.a2a_conversation_budget_eur <= 1
    error_message = "Entre 0 (excluido) y 1 € por caso."
  }
}

variable "a2a_max_instances" {
  description = "Tope de instancias por especialista (el mínimo es 0: escala a cero)."
  type        = number
  default     = 2

  validation {
    condition     = var.a2a_max_instances >= 1 && var.a2a_max_instances <= 10
    error_message = "Entre 1 y 10 (es una PoC)."
  }
}

variable "case_review_workflow_enabled" {
  description = "Espera humana con SLA en Workflows + disparador de Eventarc (9.G5). Pago por paso: ~0 $ en reposo."
  type        = bool
  default     = false
}

variable "review_sla_seconds" {
  description = "Plazo para decidir un caso pendiente; al vencer, el dominio lo escala (12 h = defecto de await_callback)."
  type        = number
  default     = 43200

  validation {
    condition     = var.review_sla_seconds >= 60 && var.review_sla_seconds <= 2592000
    error_message = "Entre 1 minuto y 30 días."
  }
}

variable "case_reviewers" {
  description = "Quién puede mandar la decisión al callback (workflows.callbacks.send): la consola de operaciones."
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for m in var.case_reviewers : startswith(m, "serviceAccount:") || startswith(m, "group:")])
    error_message = "serviceAccount: (la consola) o group: (operaciones); nunca usuarios sueltos ni clientes."
  }
}

variable "document_parsing_enabled" {
  description = "Pasada 3.P3: procesador Layout Parser de Document AI (en eu) para el indexer. Sin coste fijo: ~10 $ por 1.000 páginas."
  type        = bool
  default     = false
}

variable "document_events_enabled" {
  description = "Pasada 3.P5: bucket de documentos con notificaciones de Cloud Storage al tema del indexer (~0 $; se paga el almacenamiento)."
  type        = bool
  default     = false
}

variable "event_log_enabled" {
  description = "Pasada 3.P7: Managed Service for Apache Kafka (3 vCPU, 3 GiB) para el log del indexer. Cobra por horas (~0,3 $/h): solo efímero."
  type        = bool
  default     = false
}

variable "event_log_subnet" {
  description = "Subred de los brokers (projects/<p>/regions/<r>/subnetworks/<s>). Vacío = la default de la región."
  type        = string
  default     = ""
}

variable "model_armor_enabled" {
  description = "Plantilla de Model Armor del harness y plantillas de inspección de SDP. Sin coste en reposo: se paga lo evaluado (output guardrails_env)."
  type        = bool
  default     = false
}

variable "model_armor_floor_setting_enabled" {
  description = "Floor setting de Model Armor para Gemini en todo el proyecto (INSPECT_ONLY con logging). Cada llamada a Gemini consume tokens de Model Armor."
  type        = bool
  default     = false
}

# ---------- Presupuesto (budget.tf) ----------

variable "budget_email" {
  description = "Correo que recibe las alertas de presupuesto (no cortan el gasto)."
  type        = string
}

variable "budget_limit" {
  description = "Presupuesto mensual (mes natural) en la moneda de la cuenta de facturación. 1 = la capa sin coste del checkpoint S→13 (1 € por periodo)."
  type        = number
  default     = 1

  validation {
    condition     = var.budget_limit > 0
    error_message = "El presupuesto debe ser mayor que 0."
  }
}

variable "budget_alert_thresholds" {
  description = "Porcentajes de gasto real que disparan alerta; además, previsión al 100 %."
  type        = list(number)
  default     = [50, 90, 100]

  validation {
    condition     = alltrue([for t in var.budget_alert_thresholds : t > 0 && t <= 1000])
    error_message = "Porcentajes entre 1 y 1000."
  }
}

variable "phase_budget" {
  description = "Presupuesto de la fase con periodo propio (15.1): tope de la capa base + la efímera (1 + 10 €). Lo lee el barrido por Pub/Sub (15.2). null = sin presupuesto de fase."
  type = object({
    limit      = number
    start_date = string # AAAA-MM-DD (incluido)
    end_date   = string # AAAA-MM-DD (incluido)
  })
  default = null

  validation {
    condition = var.phase_budget == null || (
      try(var.phase_budget.limit > 0, false) &&
      can(regex("^\\d{4}-\\d{2}-\\d{2}$", var.phase_budget.start_date)) &&
      can(regex("^\\d{4}-\\d{2}-\\d{2}$", var.phase_budget.end_date)) &&
      # Terraform no compara cadenas con ">": AAAAMMDD como número.
      try(tonumber(replace(var.phase_budget.end_date, "-", "")) > tonumber(replace(var.phase_budget.start_date, "-", "")), false)
    )
    error_message = "limit > 0 y fechas AAAA-MM-DD con end_date posterior a start_date."
  }
}

variable "ephemeral_expires_on" {
  description = "Caducidad de la capa efímera (etiqueta expires_on). GCP no admite ':' ni mayúsculas en los valores: AAAA-MM-DD (medianoche UTC) o AAAA-MM-DDtHH-MMz (UTC). Vacío = sin etiqueta, y el barrido trata lo efímero como caducado."
  type        = string
  default     = ""

  validation {
    condition     = var.ephemeral_expires_on == "" || can(regex("^\\d{4}-\\d{2}-\\d{2}(t\\d{2}-\\d{2}z)?$", var.ephemeral_expires_on))
    error_message = "AAAA-MM-DD o AAAA-MM-DDtHH-MMz (p. ej., 2026-12-20t18-00z), siempre en UTC."
  }
}

# ---------- Identidades (identity.tf) ----------

variable "developer_members" {
  description = "Quién puede suplantar la cuenta de servicio de desarrollo desde local (user:correo)."
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for m in var.developer_members : startswith(m, "user:") || startswith(m, "group:")])
    error_message = "Solo user:<correo> o group:<correo>: las personas suplantan, no se reparten claves."
  }
}

# ---------- Red de los servicios (network.tf, 15.6) ----------

variable "services_vpc_enabled" {
  description = "VPC y subred por las que Cloud Run llega a AlloyDB (15.6). Sin coste: puede quedarse encendida. Con memorystore_enabled se crea igualmente."
  type        = bool
  default     = false
}

# ---------- Estado compartido del edge (memorystore.tf, 10.G2) ----------

variable "memorystore_enabled" {
  description = "Memorystore for Valkey (rate limiting y caché semántica) con su VPC y PSC. Coste por hora: efímero."
  type        = bool
  default     = false
}

variable "memorystore_node_type" {
  description = "SHARED_CORE_NANO (1,4 GB, sin SLA) para validar; CUSTOM_PICO o mayor si hace falta SLA."
  type        = string
  default     = "SHARED_CORE_NANO"
}

variable "memorystore_engine_version" {
  description = "Versión de Valkey: la misma que la imagen local valkey/valkey-bundle (9.0)."
  type        = string
  default     = "VALKEY_9_0"

  validation {
    condition     = startswith(var.memorystore_engine_version, "VALKEY_")
    error_message = "Memorystore for Valkey: VALKEY_8_0, VALKEY_9_0, VALKEY_9_1..."
  }
}

variable "memorystore_subnet_cidr" {
  description = "Rango de la subred de los servicios, donde viven los endpoints PSC de Memorystore y AlloyDB."
  type        = string
  default     = "10.20.0.0/24"
}

variable "memorystore_zone_suffix" {
  description = "Zona de la instancia (sin réplicas, una sola zona): <región>-<sufijo>."
  type        = string
  default     = "a"
}

# ---------- Workers con autoescalado por backlog (queue_workers.tf, 10.G4) ----------

variable "queue_workers_enabled" {
  description = "Worker pool de triaje + CREMA (autoescalado por el backlog de Pub/Sub). Necesita queue_worker_image."
  type        = bool
  default     = false
}

variable "queue_worker_image" {
  description = "Imagen del orquestador (services/orchestrator/Dockerfile) en Artifact Registry (fase 15)."
  type        = string
  default     = ""
}

variable "queue_worker_max_instances" {
  description = "Techo de instancias: el que permite la cuota TPM del modelo (scripts/capacity_plan.py)."
  type        = number
  default     = 4
}

variable "queue_worker_messages_per_instance" {
  description = "Mensajes sin confirmar por instancia antes de añadir otra (threshold del escalador)."
  type        = number
  default     = 8
}

variable "crema_image" {
  description = "Imagen de CREMA publicada por Google (comprobar la etiqueta vigente antes del apply)."
  type        = string
  default     = "us-central1-docker.pkg.dev/cloud-run-oss-images/crema-v1/autoscaler:1.0"
}

# ---------- Edge tras un balanceador con Cloud Armor (edge_armor.tf, 10.G4) ----------

variable "edge_armor_enabled" {
  description = "Edge en Cloud Run tras un ALB externo con Cloud Armor. Coste fijo del balanceador: efímero."
  type        = bool
  default     = false
}

variable "edge_image" {
  description = "Imagen del edge: ghcr.io/<owner>/genaipocs-edge-api@sha256:<digest> (variante gcp-). Vacío = sin edge."
  type        = string
  default     = ""

  validation {
    condition     = var.edge_image == "" || can(regex("^ghcr\\.io/[a-z0-9-]+/genaipocs-edge-api(:[a-z0-9.-]+)?@sha256:[0-9a-f]{64}$", var.edge_image))
    error_message = "edge_image debe ser la imagen de GHCR fijada por digest (…@sha256:<64 hex>)."
  }
}

variable "edge_enabled" {
  description = "Edge en Cloud Run directo, sin balanceador (15.4, capa base, 0 € en reposo). Con Cloud Armor: edge_armor_enabled (efímero)."
  type        = bool
  default     = false
}

variable "edge_domain" {
  description = "Dominio del certificado gestionado (HTTPS). Vacío = HTTP en el 80, solo para validar."
  type        = string
  default     = ""
}

variable "edge_max_instances" {
  description = "Instancias máximas del edge en Cloud Run."
  type        = number
  default     = 10
}

variable "edge_ban_per_minute" {
  description = "Peticiones por minuto y IP a partir de las que Cloud Armor banea temporalmente."
  type        = number
  default     = 1200
}

variable "edge_ban_seconds" {
  description = "Duración del baneo temporal por IP."
  type        = number
  default     = 300
}

variable "edge_anonymous_per_minute" {
  description = "Tope por IP sin token (holgado: el edge aplica 5/min por usuario anónimo)."
  type        = number
  default     = 120
}

variable "edge_authenticated_per_minute" {
  description = "Tope por token (holgado: el edge aplica el límite fino por plan)."
  type        = number
  default     = 600
}

# ---------- Generador de carga (load_test.tf, 10.G5) ----------

variable "load_test_enabled" {
  description = "Cloud Run job de Locust contra el edge (pago solo mientras corre). Necesita load_test_image."
  type        = bool
  default     = false
}

variable "load_test_image" {
  description = "Imagen de loadtests/Dockerfile en Artifact Registry (fase 15)."
  type        = string
  default     = ""
}

variable "load_test_host" {
  description = "URL del edge a probar. Vacío = el edge tras Cloud Armor (edge_url) si edge_armor_enabled."
  type        = string
  default     = ""
}

variable "load_test_profile" {
  description = "Nombre del perfil del edge que se prueba (prefijo de los CSV): ingenuo, sin_cache, protegido."
  type        = string
  default     = "protegido"
}

variable "load_test_peak" {
  description = "Usuarios en el pico (LOAD_PEAK de la forma FestivalOnSale)."
  type        = number
  default     = 200
}

variable "load_test_cpu" {
  description = "vCPU del job (= procesos de Locust con --processes -1); la memoria, 1 GiB por vCPU."
  type        = number
  default     = 8

  validation {
    condition     = contains([1, 2, 4, 6, 8], var.load_test_cpu)
    error_message = "Cloud Run admite 1, 2, 4, 6 u 8 vCPU por instancia."
  }
}

variable "load_test_signing_key_secret" {
  description = "Secret de Secret Manager con la clave privada de los tokens de prueba (vacío = sin montar)."
  type        = string
  default     = ""
}

# ---------- Fase 11.G1: observabilidad (observability.tf) ----------

variable "observability_enabled" {
  description = "Roles del collector (Telemetry API y Managed Prometheus), retención y exclusiones de logs, canal de guardia y alertas."
  type        = bool
  default     = false
}

variable "log_retention_days" {
  description = "Retención del bucket _Default de Cloud Logging. Hasta 30 días va incluida en el precio de ingesta."
  type        = number
  default     = 30

  validation {
    condition     = var.log_retention_days >= 1 && var.log_retention_days <= 3650
    error_message = "Cloud Logging admite de 1 a 3650 días."
  }
}

variable "runbook_base_url" {
  description = "Raíz del repo con docs/runbook-incidentes.md, para el enlace de cada alerta (11.G2)."
  type        = string
  default     = "https://github.com/SergioVelmay/GenAI_PoCs/blob/main"
}

# ---------- Pasada 6.P3: OAuth saliente (Agent Identity 3LO) ----------

variable "partner_enabled" {
  description = "Auth provider 3LO del partner, su endpoint en Agent Registry y el binding. Exige agent_gateway_enabled."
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

variable "partner_return_url" {
  description = "Adónde vuelve el cliente tras autorizar (continue URI)."
  type        = string
  default     = "https://app.genaipocs.example/partner/linked"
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

variable "partner_agent_urn" {
  description = "URN del agente en Agent Registry (urn:agent:...), tras desplegarlo. Vacío = sin binding."
  type        = string
  default     = ""
}

variable "partner_endpoint_urn" {
  description = "URN del endpoint del partner en Agent Registry (urn:endpoint:...). Vacío = sin binding."
  type        = string
  default     = ""
}

# ---------- Pasada 12.P5: evaluación online gestionada (online_eval.tf) ----------

variable "online_eval_enabled" {
  description = "Online Monitor de Agent Platform sobre el booking agent (requiere Agent Runtime). Pago por evaluación."
  type        = bool
  default     = false
}

variable "vector_db_enabled" {
  description = "Pasada 4.P3: AlloyDB (primaria zonal de 2 vCPU, ~0,3 $/h) solo con IAM e IP pública restringida, para PgRetrieval con ScaNN. Solo efímero."
  type        = bool
  default     = false
}

variable "vector_db_subscription" {
  description = "Pasada 4.P3: STANDARD (de pago, 2 vCPU) o TRIAL (gratis 30 días, uno por proyecto, 8 vCPU)."
  type        = string
  default     = "STANDARD"

  validation {
    condition     = contains(["STANDARD", "TRIAL"], var.vector_db_subscription)
    error_message = "vector_db_subscription: STANDARD o TRIAL."
  }
}

variable "vector_db_client_cidr" {
  description = "Pasada 4.P3: tu IP pública con máscara (203.0.113.7/32), la única red externa autorizada en AlloyDB."
  type        = string
  default     = ""
}

# ---------- Servicios en Cloud Run (15.4) ----------

variable "retrieval_enabled" {
  description = "Retrieval en Cloud Run sobre Firestore (15.4). Escala a cero: 0 € en reposo."
  type        = bool
  default     = false
}

variable "retrieval_image" {
  description = "Imagen del retrieval: ghcr.io/<owner>/genaipocs-retrieval@sha256:<digest> (variante gcp-). Vacío = sin servicio."
  type        = string
  default     = ""

  validation {
    condition     = var.retrieval_image == "" || can(regex("^ghcr\\.io/[a-z0-9-]+/genaipocs-retrieval(:[a-z0-9.-]+)?@sha256:[0-9a-f]{64}$", var.retrieval_image))
    error_message = "retrieval_image debe ser la imagen de GHCR fijada por digest (…@sha256:<64 hex>)."
  }
}

variable "mcp_services_enabled" {
  description = "Servidores MCP y gateway propio en Cloud Run (15.4, capa base, 0 € en reposo). Privados con IAM."
  type        = bool
  default     = false
}

variable "mcp_image" {
  description = "Imagen común de los servidores MCP: ghcr.io/<owner>/genaipocs-mcp-servers@sha256:<digest> (variante gcp-). Vacío = sin servicios."
  type        = string
  default     = ""

  validation {
    condition     = var.mcp_image == "" || can(regex("^ghcr\\.io/[a-z0-9-]+/genaipocs-mcp-servers(:[a-z0-9.-]+)?@sha256:[0-9a-f]{64}$", var.mcp_image))
    error_message = "mcp_image debe ser la imagen de GHCR fijada por digest (…@sha256:<64 hex>)."
  }
}

variable "ticketing_enabled" {
  description = "ticketing_api en Cloud Run sobre AlloyDB (15.6). Escala a cero, pero exige vector_db_enabled (efímero) y services_vpc_enabled."
  type        = bool
  default     = false
}

variable "ticketing_image" {
  description = "Imagen de ticketing_api: ghcr.io/<owner>/genaipocs-ticketing-api@sha256:<digest> (variante gcp-). Vacío = sin servicio."
  type        = string
  default     = ""

  validation {
    condition     = var.ticketing_image == "" || can(regex("^ghcr\\.io/[a-z0-9-]+/genaipocs-ticketing-api(:[a-z0-9.-]+)?@sha256:[0-9a-f]{64}$", var.ticketing_image))
    error_message = "ticketing_image debe ser la imagen de GHCR fijada por digest (…@sha256:<64 hex>)."
  }
}

variable "ticketing_api_url" {
  description = "URL de otro ticketing_api para las tools. Vacío = el de ticketing_enabled; sin él, las tools responden que el servicio no está disponible."
  type        = string
  default     = ""

  validation {
    condition     = var.ticketing_api_url == "" || startswith(var.ticketing_api_url, "https://")
    error_message = "ticketing_api_url debe ser https://."
  }
}

variable "collector_image" {
  description = "Imagen del collector de OpenTelemetry (contrib) para el sidecar, fijada por digest. De GHCR: Cloud Run no mezcla imágenes de ghcr.io con las de otros registros en un servicio."
  type        = string
  default     = "ghcr.io/open-telemetry/opentelemetry-collector-releases/opentelemetry-collector-contrib:0.167.0@sha256:f563e1c93442c64c14b6922c9ec92ef611b74af509987e17014e685d64f2b8d0"

  validation {
    condition     = can(regex("^ghcr\\.io/.+@sha256:[0-9a-f]{64}$", var.collector_image))
    error_message = "collector_image debe venir de GHCR (como las imágenes de los servicios) y fijada por digest."
  }
}

variable "services_cpu_idle" {
  description = "CPU solo durante las peticiones (true) o siempre asignada mientras vive la instancia (false). Con true se pierden las trazas: el SDK y el collector no vacían sus lotes (15.4)."
  type        = bool
  default     = false
}

variable "mcp_max_instances" {
  description = "Máximo de instancias de cada servicio MCP. 1 hasta medir con 2 el modo sin estado de FastMCP: con sesiones en memoria, una petición puede caer en la instancia que no la tiene."
  type        = number
  default     = 1

  validation {
    condition     = var.mcp_max_instances >= 1 && var.mcp_max_instances <= 10
    error_message = "mcp_max_instances va de 1 a 10."
  }
}

variable "services_max_instances" {
  description = "Máximo de instancias por servicio de Cloud Run (tope de coste y de concurrencia)."
  type        = number
  default     = 2

  validation {
    condition     = var.services_max_instances >= 1 && var.services_max_instances <= 10
    error_message = "services_max_instances va de 1 a 10."
  }
}
