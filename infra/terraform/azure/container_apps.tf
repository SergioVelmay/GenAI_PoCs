# 14 B.5: servicios en Azure Container Apps (escala a cero) dentro de una VNet propia.
# Desactivado por defecto (container_apps_enabled). Capa efímera: se destruye al cerrar la sesión.
#
# - Red: entorno con workload profiles (solo el perfil Consumption) en una subred /27 delegada,
#   con service endpoint de Cosmos DB. La cuenta de Cosmos admite esa subred y la IP de quien
#   despliega; las IPs de salida de un entorno sin VNet cambian y no se pueden fijar en su firewall.
#   Sin private endpoint (cargo de gestión del plan dedicado). Coste medido en la 14 B.5: el
#   balanceador estándar y las IPs públicas del grupo de infraestructura que crea el entorno.
# - Cómputo: min_replicas = 0; sin peticiones no hay réplicas ni coste de cómputo (y la concesión
#   gratuita mensual de la suscripción cubre las pruebas). Escala por peticiones concurrentes.
# - Identidad: una identidad asignada por el sistema por aplicación, con roles de datos de Cosmos,
#   Cognitive Services OpenAI User en Foundry y Monitoring Metrics Publisher en App Insights.
# - Telemetría: collector OTLP como sidecar (infra/otel/collector-azure.yaml) que escribe en App
#   Insights con la identidad: la ingesta solo admite Entra ID (local_authentication_disabled).
# - Entrada: HTTPS de Container Apps, solo para container_apps_allowed_cidrs mientras no haya
#   Front Door + WAF (14 B.9). Uvicorn confía en X-Forwarded-For solo si llega de Envoy (100.100.0.0/17).

locals {
  container_apps_on = var.container_apps_enabled
  # El entorno y la red los usan también los agentes (queue_workers.tf).
  apps_env = local.container_apps_on ? 1 : 0

  apps_subnet_cidr = cidrsubnet(var.container_apps_vnet_cidr, 27 - tonumber(split("/", var.container_apps_vnet_cidr)[1]), 0)

  collector_on = local.container_apps_on && var.observability_enabled

  # Rango que reserva un entorno con workload profiles para su infraestructura (Envoy incluido).
  envoy_cidr = "100.100.0.0/17"

  # Variables comunes de todos los servicios. El SDK exporta por OTLP/HTTP al sidecar
  # (127.0.0.1:4318, el valor por defecto).
  base_env = {
    ENVIRONMENT           = "dev"
    TELEMETRY__LOG_FORMAT = "json"
    TELEMETRY__EXPORTER   = local.collector_on ? "otlp" : "none"
  }

  # Solo los servicios con `models`: Azure OpenAI con la identidad gestionada.
  llm_env = local.container_apps_on ? {
    LLM_PROVIDER                        = "azure"
    AZURE_OPENAI__ENDPOINT              = "https://${local.foundry_subdomain}.openai.azure.com/"
    AZURE_OPENAI__CHAT_DEPLOYMENT       = var.foundry_models.chat.name
    AZURE_OPENAI__CHEAP_CHAT_DEPLOYMENT = var.foundry_models.cheap_chat.name
    AZURE_OPENAI__EMBEDDING_DEPLOYMENT  = var.foundry_models.embedding.name
    AZURE_OPENAI__JUDGE_DEPLOYMENT      = var.foundry_models.judge.name
  } : {}

  # Solo los servicios con `knowledge`: la base de conocimiento en Cosmos DB.
  knowledge_env = local.container_apps_on ? {
    RETRIEVAL__BACKEND    = "cosmos"
    RETRIEVAL__EMBEDDINGS = "azure"
    COSMOS__ENDPOINT      = try(azurerm_cosmosdb_account.knowledge[0].endpoint, "")
    COSMOS__DATABASE      = try(azurerm_cosmosdb_sql_database.genaipocs[0].name, "")
    COSMOS__CONTAINER     = try(azapi_resource.cosmos_container[0].name, "")
  } : {}

  # Un servicio público normal: puerto 8000, con modelos y Cosmos, y escala a cero.
  # - external: false = solo desde dentro del entorno (sin restricción de IP: no es alcanzable).
  # - models: rol de Foundry y sus variables; knowledge: lo mismo con los datos de Cosmos. Sin
  #   ellos, mínimo privilegio.
  # - queues: colas de Service Bus que consume. Con ellas es un worker: sin ingress ni sondas HTTP, y
  #   escala por mensajes y no por peticiones.
  # - secrets: variable → valor, como secreto de Container Apps y no en claro en la revisión.
  # - identity_ids: identidades asignadas por el usuario, además de la del sistema.
  # - startup_failures: sondas de arranque fallidas (una cada 3 s) antes de reiniciar el contenedor.
  public_service = {
    startup_failures = 10
    port             = 8000
    external         = true
    models           = true
    knowledge        = true
    queues           = []
    command          = null
    min_replicas     = 0
    max_replicas     = var.container_apps_max_replicas
    secrets          = {}
    identity_ids     = []
  }

  # Más rtvpg y rtvsrch (14 B.8a, private_data.tf) con PostgreSQL y AI Search encendidos, y
  # ticketing_api, los servidores MCP y su gateway (14 B.8b, mcp_apps.tf), y los agentes
  # (queue_workers.tf).
  container_apps = merge(local.container_apps_on ? {
    edge_api = merge(local.public_service, {
      short = "edge"
      image = var.container_images.edge_api
      cpu   = 0.5
      # Solo el edge mira la IP del cliente (rate limit anónimo, fase 10). Envoy llega desde el
      # rango reservado de la plataforma (medido en la 14 B.5: 100.100.0.x, no la subred) y añade
      # la IP real a la derecha de X-Forwarded-For: uvicorn toma la última que no es de confianza.
      args = ["--forwarded-allow-ips", local.envoy_cidr]
      env = {
        EDGE__CASES_BACKEND = "disabled" # Los casos necesitan PostgreSQL y los workers.
        EDGE__ANSWER_MODE   = var.edge_answer_mode
        # Bearer opcional: sin token, anónimo por IP. Las App Registrations llegan en la 14 B.7.
        EDGE__JWKS_URI = "https://login.microsoftonline.com/${data.azurerm_client_config.current.tenant_id}/discovery/v2.0/keys"
        EDGE__ISSUER   = "https://login.microsoftonline.com/${data.azurerm_client_config.current.tenant_id}/v2.0"
      }
    })
    retrieval = merge(local.public_service, {
      short = "rtv"
      image = var.container_images.retrieval
      cpu   = 0.5
      args  = []
      env   = {}
    })
  } : {}, local.private_retrieval_apps, local.mcp_apps, local.agent_apps)
}

resource "azurerm_virtual_network" "apps" {
  count               = local.apps_env
  name                = "vnet-${local.caf_suffix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  address_space       = [var.container_apps_vnet_cidr]
  tags                = local.ephemeral_tags
}

resource "azurerm_subnet" "apps" {
  count                = local.apps_env
  name                 = "snet-cae"
  resource_group_name  = azurerm_resource_group.main.name
  virtual_network_name = azurerm_virtual_network.apps[0].name
  address_prefixes     = [local.apps_subnet_cidr] # /27: el mínimo con workload profiles.

  delegation {
    name = "container-apps"
    service_delegation {
      name    = "Microsoft.App/environments"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }

  # Tráfico a Cosmos DB por la red troncal de Azure con la identidad de la subred (gratis).
  service_endpoint {
    service = "Microsoft.AzureCosmosDB"
  }
}

moved {
  from = azurerm_container_app_environment.workers
  to   = azurerm_container_app_environment.main
}

resource "azurerm_container_app_environment" "main" {
  count                    = local.apps_env
  name                     = "cae-${local.caf_suffix}"
  location                 = azurerm_resource_group.main.location
  resource_group_name      = azurerm_resource_group.main.name
  infrastructure_subnet_id = azurerm_subnet.apps[0].id
  # Grupo que crea la plataforma (balanceador e IPs): con nombre propio para verlo en el inventario.
  infrastructure_resource_group_name = "${azurerm_resource_group.main.name}-cae"
  # Logs de consola y del sistema por Azure Monitor (diagnostic setting, abajo); sin
  # observabilidad, solo streaming. No "log-analytics": escribe con la clave compartida del
  # workspace, que está desactivada (solo Entra ID), y los logs se pierden sin error (14 B.5).
  logs_destination = var.observability_enabled ? "azure-monitor" : null
  tags             = local.ephemeral_tags

  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }
}

# Logs de consola y del sistema al workspace de la capa base (tope diario de 0,1 GB), en tablas
# propias (ContainerAppConsoleLogs, ContainerAppSystemLogs) y sin clave compartida.
resource "azurerm_monitor_diagnostic_setting" "apps_env" {
  count                          = local.apps_env == 1 && var.observability_enabled ? 1 : 0
  name                           = "diag-cae-logs"
  target_resource_id             = azurerm_container_app_environment.main[0].id
  log_analytics_workspace_id     = azurerm_log_analytics_workspace.main[0].id
  log_analytics_destination_type = "Dedicated"

  enabled_log {
    category = "ContainerAppConsoleLogs"
  }
  enabled_log {
    category = "ContainerAppSystemLogs"
  }
}

resource "azurerm_container_app" "service" {
  for_each                     = local.container_apps
  name                         = "ca-${each.value.short}-${local.caf_suffix}"
  container_app_environment_id = azurerm_container_app_environment.main[0].id
  resource_group_name          = azurerm_resource_group.main.name
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = local.ephemeral_tags

  identity {
    type         = length(each.value.identity_ids) > 0 ? "SystemAssigned, UserAssigned" : "SystemAssigned"
    identity_ids = length(each.value.identity_ids) > 0 ? each.value.identity_ids : null
  }

  dynamic "secret" {
    for_each = each.value.secrets
    content {
      name  = lower(replace(secret.key, "/_+/", "-"))
      value = secret.value
    }
  }

  dynamic "secret" {
    for_each = local.collector_on ? [1] : []
    content {
      # Con local_authentication_disabled solo identifica el recurso; aun así, fuera de la vista.
      name  = "appinsights-connection-string"
      value = azurerm_application_insights.main[0].connection_string
    }
  }

  dynamic "ingress" {
    for_each = length(each.value.queues) == 0 ? [1] : []
    content {
      external_enabled           = each.value.external
      target_port                = each.value.port
      transport                  = "auto"
      allow_insecure_connections = false

      traffic_weight {
        latest_revision = true
        percentage      = 100
      }

      dynamic "ip_security_restriction" {
        for_each = each.value.external ? local.ingress_cidrs : {}
        content {
          name             = ip_security_restriction.key
          action           = "Allow"
          ip_address_range = ip_security_restriction.value
        }
      }
    }
  }

  template {
    min_replicas = each.value.min_replicas
    max_replicas = each.value.max_replicas

    polling_interval_in_seconds = length(each.value.queues) > 0 ? 15 : null
    cooldown_period_in_seconds  = length(each.value.queues) > 0 ? 120 : null

    dynamic "http_scale_rule" {
      for_each = length(each.value.queues) == 0 ? [1] : []
      content {
        name                = "http-concurrency"
        concurrent_requests = "10"
      }
    }

    # Sin connection strings (local_auth desactivado): KEDA lee la cola con la identidad.
    dynamic "custom_scale_rule" {
      for_each = each.value.queues
      content {
        name             = replace(custom_scale_rule.value, "/[._]/", "-")
        custom_rule_type = "azure-servicebus"
        metadata = {
          queueName              = custom_scale_rule.value
          namespace              = azurerm_servicebus_namespace.main.name
          messageCount           = tostring(var.queue_worker_messages_per_replica)
          activationMessageCount = "0"
        }
        identity_id = "System" # azurerm 5.x: con mayúscula (en 4.x, "system").
      }
    }

    container {
      name    = replace(each.key, "_", "-")
      image   = each.value.image
      cpu     = each.value.cpu
      memory  = "${each.value.cpu * 2}Gi"
      command = each.value.command
      args    = length(each.value.args) > 0 ? each.value.args : null

      dynamic "env" {
        for_each = merge(
          local.base_env,
          each.value.models ? local.llm_env : {},
          each.value.knowledge ? local.knowledge_env : {},
          each.value.env,
        )
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = each.value.secrets
        content {
          name        = env.key
          secret_name = lower(replace(env.key, "/_+/", "-"))
        }
      }

      dynamic "startup_probe" {
        for_each = length(each.value.queues) == 0 ? [1] : []
        content {
          transport               = "HTTP"
          path                    = "/health"
          port                    = each.value.port
          interval_seconds        = 3
          failure_count_threshold = each.value.startup_failures
        }
      }

      dynamic "readiness_probe" {
        for_each = length(each.value.queues) == 0 ? [1] : []
        content {
          transport = "HTTP"
          path      = each.key == "edge_api" ? "/ready" : "/health"
          port      = each.value.port
        }
      }
    }

    dynamic "container" {
      for_each = local.collector_on ? [1] : []
      content {
        name   = "otel-collector"
        image  = var.otel_collector_image
        cpu    = 0.25
        memory = "0.5Gi"
        # La configuración viaja en una variable: sin volúmenes ni ficheros en el entorno.
        args = ["--config=env:OTELCOL_CONFIG"]

        env {
          name  = "OTELCOL_CONFIG"
          value = file("${path.module}/../../otel/collector-azure.yaml")
        }
        env {
          name        = "APPLICATIONINSIGHTS_CONNECTION_STRING"
          secret_name = "appinsights-connection-string"
        }
      }
    }
  }

  lifecycle {
    precondition {
      condition     = var.cosmos_enabled && var.foundry_enabled
      error_message = "container_apps_enabled exige cosmos_enabled y foundry_enabled (retrieval contra Cosmos con embeddings de Foundry)."
    }
    precondition {
      condition     = can(regex("^[a-z0-9./-]+(:[A-Za-z0-9._-]+)?(@sha256:[a-f0-9]{64})?$", each.value.image)) && each.value.image != ""
      error_message = "container_images necesita la imagen de cada servicio (mejor fijada por digest)."
    }
  }
}

# Embeddings (retrieval) y modelos de chat (edge generativo) con Entra ID.
resource "azurerm_role_assignment" "service_foundry_openai" {
  for_each             = { for name, app in azurerm_container_app.service : name => app if local.container_apps[name].models }
  scope                = azurerm_cognitive_account.foundry[0].id
  role_definition_name = "Cognitive Services OpenAI User"
  principal_id         = each.value.identity[0].principal_id
}

# El sidecar escribe trazas, métricas y logs con la identidad de la aplicación.
resource "azurerm_role_assignment" "service_appinsights" {
  for_each             = local.collector_on ? azurerm_container_app.service : {}
  scope                = azurerm_application_insights.main[0].id
  role_definition_name = "Monitoring Metrics Publisher"
  principal_id         = each.value.identity[0].principal_id
}
