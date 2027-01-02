# Agentes del flujo asíncrono en Azure Container Apps: workers con autoescalado por cola (KEDA
# gestionado, 10.6) y especialistas A2A con Entra ID (9.5). Desactivado por defecto
# (queue_workers_enabled). Capa efímera, salvo la identidad del orquestador.
#
#   support.emails ─KEDA─▶ ca-triage (triaje + relay) ─outbox─▶ case.triaged.<especialista>
#   case.triaged.* ─KEDA─▶ ca-cases (orquestador + relay) ──A2A, token de Entra──▶ ca-a2a<especialista>
#                                     └─outbox─▶ case.outcomes        (ingress interna del entorno)
#
# - Dos workers y no uno por especialista: con A2A, ca-cases solo reenvía el caso y espera; quien
#   llama al modelo es cada especialista. KEDA toma la regla que pida más réplicas.
# - El relay del outbox va en los dos: cada uno publica lo que escribe. Con el relay en un solo
#   worker, al quedar a cero réplicas sus eventos esperarían hasta el siguiente email.
# - La regla equivale a la del controlador local (scripts/queue_autoscaler.py):
#   réplicas = ceil(mensajes / messageCount), entre 0 y max; a 0 tras el cooldown.
# - A2A sin secretos: ca-cases pide el token con una identidad **asignada por el usuario** (gratis,
#   capa base, a2a_identity_enabled). Su object ID va a la lista de cada especialista y al app role
#   `cases:handle` de `azure-identity`; con la del sistema, cambiaría en cada sesión.
# - Mínimo privilegio: solo llaman al modelo el triaje y los especialistas; solo leen Cosmos los dos
#   que usan la base de conocimiento. En PostgreSQL, un perfil por papel
#   (`scripts/grant_postgres_principal.py --profile triage|cases|specialist`).
# - Coste: en reposo, sin réplicas; cada caso, sus llamadas al modelo. El entorno sí cobra.

locals {
  queue_workers_on = local.container_apps_on && var.queue_workers_enabled

  # Nombre de cada aplicación (el de su identidad y el de su rol de PostgreSQL).
  a2a_specialists = {
    refunds   = { short = "a2aref", knowledge = true }
    creative  = { short = "a2acre", knowledge = false }
    knowledge = { short = "a2akno", knowledge = true }
  }
  a2a_urls = { for name, specialist in local.a2a_specialists :
    name => "https://ca-${specialist.short}-${local.caf_suffix}.internal.${local.apps_domain}"
  }

  # Variables de PostgreSQL con Entra ID, sin el usuario (el nombre de cada aplicación).
  agents_postgres_env = {
    POSTGRES__HOST     = try(azurerm_postgresql_flexible_server.vector_db[0].fqdn, "")
    POSTGRES__PORT     = "5432"
    POSTGRES__DATABASE = "genaipocs"
    POSTGRES__AUTH     = "azure"
    POSTGRES__SSL      = "require"
  }

  agents_env = merge(local.llm_env, local.agents_postgres_env, {
    # Explícita: el valor por defecto (127.0.0.1:8000) es el propio especialista.
    TICKETING_API__BASE_URL  = "https://${local.ticketing_app}.internal.${local.apps_domain}"
    TICKETING_API__TIMEOUT_S = "30"
    # El SDK de A2A añade unos 50 spans vacíos por caso; los de la aplicación no cambian.
    OTEL_INSTRUMENTATION_A2A_SDK_ENABLED = "false"
    GUARDRAILS__CONVERSATION_BUDGET_EUR  = tostring(var.agents_conversation_budget_eur)
  })

  workers_env = merge(local.agents_env, {
    ORCHESTRATOR__BROKER                   = "servicebus"
    SERVICE_BUS__FULLY_QUALIFIED_NAMESPACE = "${azurerm_servicebus_namespace.main.name}.servicebus.windows.net"
    # Casos en paralelo por cola y réplica. Un B1ms admite 50 conexiones: con 2 y el máximo de
    # réplicas por defecto, los workers usan como mucho unas 25.
    ORCHESTRATOR__PREFETCH = "2"
  })

  a2a_env = {
    A2A__IDENTITY          = "azure"
    A2A__ISSUER            = local.mcp_env.MCP__ISSUER
    A2A__JWKS_URI          = local.mcp_env.MCP__JWKS_URI
    A2A__AUDIENCE_TEMPLATE = "api://${data.azurerm_client_config.current.tenant_id}/genaipocs-agents/{specialist}"
  }

  queue_worker = merge(local.public_service, {
    image        = var.queue_worker_image
    command      = ["python", "-m", "orchestrator.worker"]
    cpu          = 0.5
    port         = null # Sin ingress: no recibe peticiones, consume colas.
    external     = false
    models       = false
    knowledge    = false
    max_replicas = var.queue_worker_max_replicas
  })

  # Con un filtro y no con `? :`: Terraform exige el mismo tipo en las dos ramas, y un worker (sin
  # puerto) y un especialista no lo tienen.
  agent_apps = { for name, app in merge(
    {
      triage_worker = merge(local.queue_worker, {
        short  = "triage"
        args   = ["triage", "relay"]
        models = true
        queues = ["support.emails"]
        env = merge(local.workers_env, {
          POSTGRES__USER          = "ca-triage-${local.caf_suffix}"
          TELEMETRY__SERVICE_NAME = "genaipocs-triage-worker"
        })
      })
      cases_worker = merge(local.queue_worker, {
        short = "cases"
        # Con la espera humana, también aplica las decisiones (case.reviews).
        args         = concat(keys(local.a2a_specialists), var.case_review_enabled ? ["review"] : [], ["relay"])
        queues       = concat(values(local.orchestrator_triaged_queues), var.case_review_enabled ? [local.case_review_queues.reviews] : [])
        identity_ids = azurerm_user_assigned_identity.orchestrator[*].id
        # Lleva la configuración del modelo porque el gateway se construye al arrancar, pero sin rol
        # en Foundry: quien lo llama es el especialista.
        env = merge(local.workers_env, local.a2a_env, {
          POSTGRES__USER                  = "ca-cases-${local.caf_suffix}"
          TELEMETRY__SERVICE_NAME         = "genaipocs-cases-worker"
          ORCHESTRATOR__SPECIALISTS       = "a2a"
          A2A__URLS                       = jsonencode(local.a2a_urls)
          A2A__MANAGED_IDENTITY_CLIENT_ID = try(azurerm_user_assigned_identity.orchestrator[0].client_id, "")
        })
      })
    },
    { for name, specialist in local.a2a_specialists : "a2a_${name}" => merge(local.public_service, {
      short     = specialist.short
      image     = var.queue_worker_image
      cpu       = 0.5
      external  = false
      knowledge = specialist.knowledge
      # Cargan más que los otros servicios (agente, harness y retrieval): 90 s para arrancar.
      startup_failures = 30
      # El ENTRYPOINT de la imagen ya es el servidor A2A; la URL es la que anuncia la Agent Card.
      args = [name, "--public-url", local.a2a_urls[name]]
      env = merge(local.agents_env, local.a2a_env, {
        POSTGRES__USER          = "ca-${specialist.short}-${local.caf_suffix}"
        TELEMETRY__SERVICE_NAME = "genaipocs-a2a-${name}"
        # Solo el orquestador: el traspaso trae el customer_id y nadie más puede afirmarlo.
        A2A__ALLOWED_CALLERS = jsonencode(azurerm_user_assigned_identity.orchestrator[*].principal_id)
      })
    }) },
  ) : name => app if local.queue_workers_on }

  # Cola → aplicación que la consume, para los permisos.
  worker_queues = merge([for name, app in local.agent_apps : { for queue in app.queues : queue => name }]...)
  queue_ids = merge(
    { for queue in azurerm_servicebus_queue.support_emails : queue.name => queue.id },
    { for queue in azurerm_servicebus_queue.case_triaged : queue.name => queue.id },
    { for queue in azurerm_servicebus_queue.case_review : queue.name => queue.id },
  )
}

# También sin workers, con orchestrator_queues_enabled (14 A.7, orchestrator_queues.tf).
resource "azurerm_servicebus_queue" "support_emails" {
  count                                = local.orchestrator_queues_on ? 1 : 0
  name                                 = "support.emails"
  namespace_id                         = azurerm_servicebus_namespace.main.id
  max_delivery_count                   = var.max_deliveries
  lock_duration                        = "PT5M" # Un caso con LLM tarda segundos o minutos.
  dead_lettering_on_message_expiration = true
}

# Capa base, sin coste: el app role `cases:handle` de `azure-identity` se asigna a su object ID.
resource "azurerm_user_assigned_identity" "orchestrator" {
  count               = var.a2a_identity_enabled ? 1 : 0
  name                = "id-orch-${local.caf_suffix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

# Recibir y leer la longitud de la cola (KEDA lee propiedades de runtime, que exigen este rol), solo
# en las colas de cada worker.
resource "azurerm_role_assignment" "worker_queue" {
  for_each             = local.worker_queues
  scope                = local.queue_ids[each.key]
  role_definition_name = "Azure Service Bus Data Owner"
  principal_id         = azurerm_container_app.service[each.value].identity[0].principal_id
}

# El relay publica cualquier evento del outbox: cualquiera de las colas del flujo.
resource "azurerm_role_assignment" "worker_sender" {
  for_each             = toset([for name, app in local.agent_apps : name if length(app.queues) > 0])
  scope                = azurerm_servicebus_namespace.main.id
  role_definition_name = "Azure Service Bus Data Sender"
  principal_id         = azurerm_container_app.service[each.key].identity[0].principal_id
}

# Los requisitos se comprueban al planificar, antes de crear nada que cobre.
resource "terraform_data" "agents_requirements" {
  count = var.queue_workers_enabled ? 1 : 0

  lifecycle {
    precondition {
      condition     = var.container_apps_enabled && var.vector_db_enabled && var.mcp_apps_enabled
      error_message = "queue_workers_enabled exige container_apps_enabled, vector_db_enabled (casos, outbox y aprobaciones) y mcp_apps_enabled (ticketing_api)."
    }
    precondition {
      condition     = var.a2a_identity_enabled
      error_message = "A2A con Entra ID necesita a2a_identity_enabled (y su object ID en a2a_orchestrator_principal_id de azure-identity)."
    }
    precondition {
      condition     = var.queue_worker_image != ""
      error_message = "queue_workers_enabled exige queue_worker_image (imagen del orquestador)."
    }
  }
}
