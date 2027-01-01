# Agentes del flujo asíncrono: plan simulado (sin credenciales, sin red, sin coste) de los workers con
# KEDA y de los especialistas A2A con Entra ID: escala a cero por cola, entrada interna, una sola
# identidad que puede llamarlos y mínimo privilegio.
#
#   terraform test   (en infra/terraform/azure; lo ejecuta la CI)

mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = {
      tenant_id       = "00000000-0000-0000-0000-000000000001"
      object_id       = "00000000-0000-0000-0000-000000000002"
      subscription_id = "00000000-0000-0000-0000-000000000003"
    }
  }

  mock_resource "azurerm_cosmosdb_account" {
    override_during = plan
    defaults = {
      id       = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.DocumentDB/databaseAccounts/cosmos-genaipocs-dev-swc-001"
      endpoint = "https://cosmos-genaipocs-dev-swc-001.documents.azure.com:443/"
    }
  }

  mock_resource "azurerm_cosmosdb_sql_database" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.DocumentDB/databaseAccounts/cosmos-genaipocs-dev-swc-001/sqlDatabases/genaipocs"
    }
  }

  mock_resource "azurerm_container_app_environment" {
    override_during = plan
    defaults = {
      id             = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.App/managedEnvironments/cae-genaipocs-dev-swc-001"
      default_domain = "ejemplo.swedencentral.azurecontainerapps.io"
    }
  }

  mock_resource "azurerm_user_assigned_identity" {
    override_during = plan
    defaults = {
      id           = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-mcpgw-genaipocs-dev-swc-001"
      client_id    = "00000000-0000-0000-0000-0000000000aa"
      principal_id = "00000000-0000-0000-0000-0000000000bb"
    }
  }

  mock_resource "azurerm_servicebus_namespace" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.ServiceBus/namespaces/sb-genaipocs-dev-swc-001"
    }
  }

  mock_resource "azurerm_servicebus_queue" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.ServiceBus/namespaces/sb-genaipocs-dev-swc-001/queues/cola"
    }
  }

  mock_resource "azurerm_subnet" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.Network/virtualNetworks/vnet-genaipocs-dev-swc-001/subnets/snet-cae"
    }
  }

  mock_resource "azurerm_cognitive_account" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.CognitiveServices/accounts/aif-genaipocs-dev-swc-001"
    }
  }

  mock_resource "azurerm_application_insights" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.Insights/components/appi-genaipocs-dev-swc-001"
    }
  }

  mock_resource "azurerm_log_analytics_workspace" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.OperationalInsights/workspaces/log-genaipocs-dev-swc-001"
    }
  }

  mock_resource "azurerm_virtual_network" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.Network/virtualNetworks/vnet-genaipocs-dev-swc-001"
    }
  }

  mock_resource "azurerm_postgresql_flexible_server" {
    override_during = plan
    defaults = {
      id   = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.DBforPostgreSQL/flexibleServers/psql-genaipocs-dev-swc-001"
      fqdn = "psql-genaipocs-dev-swc-001.postgres.database.azure.com"
    }
  }

  mock_resource "azurerm_search_service" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.Search/searchServices/srch-genaipocs-dev-frc-001"
    }
  }

  mock_resource "azurerm_private_dns_zone" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.Network/privateDnsZones/privatelink.example"
    }
  }

}

mock_provider "azapi" {}

variables {
  subscription_id                = "00000000-0000-0000-0000-000000000003"
  budget_email                   = "alertas@genaipocs.example"
  cosmos_client_cidr             = "203.0.113.7/32"
  vector_db_client_cidr          = "203.0.113.7/32"
  vector_db_admin_principal_name = "admin@genaipocs.example"
  container_images = {
    edge_api      = "ghcr.io/genaipocs/genaipocs-edge-api@sha256:1111111111111111111111111111111111111111111111111111111111111111"
    retrieval     = "ghcr.io/genaipocs/genaipocs-retrieval@sha256:2222222222222222222222222222222222222222222222222222222222222222"
    ticketing_api = "ghcr.io/genaipocs/genaipocs-ticketing-api@sha256:4444444444444444444444444444444444444444444444444444444444444444"
    mcp_servers   = "ghcr.io/genaipocs/genaipocs-mcp-servers@sha256:5555555555555555555555555555555555555555555555555555555555555555"
  }
  container_apps_enabled       = true
  cosmos_enabled               = true
  foundry_enabled              = true
  vector_db_enabled            = true
  mcp_apps_enabled             = true
  mcp_gateway_identity_enabled = true
  mcp_gateway_client_id        = "00000000-0000-0000-0000-0000000000dd"
  mcp_demo_customer_id         = "cus_0000001"
  a2a_identity_enabled         = true
  queue_workers_enabled        = true
  queue_worker_image           = "ghcr.io/genaipocs/genaipocs-agents@sha256:3333333333333333333333333333333333333333333333333333333333333333"
}

run "off_by_default" {
  command = plan

  variables {
    a2a_identity_enabled  = false
    queue_workers_enabled = false
  }

  assert {
    condition     = length([for name in keys(azurerm_container_app.service) : name if endswith(name, "_worker") || startswith(name, "a2a_")]) == 0 && length(azurerm_user_assigned_identity.orchestrator) == 0 && length(azurerm_servicebus_queue.support_emails) == 0
    error_message = "Sin queue_workers_enabled no hay agentes, identidad ni colas."
  }
}

run "orchestrator_identity_alone_costs_nothing" {
  command = plan

  variables {
    container_apps_enabled = false
    mcp_apps_enabled       = false
    queue_workers_enabled  = false
  }

  assert {
    condition     = length(azurerm_user_assigned_identity.orchestrator) == 1 && azurerm_user_assigned_identity.orchestrator[0].tags["layer"] != "ephemeral" && length(azurerm_container_app_environment.main) == 0
    error_message = "La identidad es de la capa base: el app role asignado sobrevive a las sesiones."
  }
}

run "workers_scale_to_zero_by_queue_without_ingress" {
  command = plan

  assert {
    condition     = alltrue([for name in ["triage_worker", "cases_worker"] : length(azurerm_container_app.service[name].ingress) == 0 && azurerm_container_app.service[name].template[0].min_replicas == 0 && length(azurerm_container_app.service[name].template[0].http_scale_rule) == 0 && length(azurerm_container_app.service[name].template[0].container[0].startup_probe) == 0])
    error_message = "Un worker no recibe peticiones: sin ingress ni sondas HTTP, y a cero sin mensajes."
  }

  assert {
    condition = (
      [for rule in azurerm_container_app.service["triage_worker"].template[0].custom_scale_rule : rule.metadata["queueName"]] == ["support.emails"]
      && toset([for rule in azurerm_container_app.service["cases_worker"].template[0].custom_scale_rule : rule.metadata["queueName"]]) == toset(["case.triaged.refunds", "case.triaged.creative", "case.triaged.knowledge"])
      && alltrue([for rule in azurerm_container_app.service["cases_worker"].template[0].custom_scale_rule : rule.identity_id == "System" && rule.custom_rule_type == "azure-servicebus"])
    )
    error_message = "KEDA mira las colas de cada worker con su identidad, sin cadenas de conexión."
  }

  assert {
    condition     = azurerm_container_app.service["triage_worker"].template[0].container[0].args == tolist(["triage", "relay"]) && contains(azurerm_container_app.service["cases_worker"].template[0].container[0].args, "relay")
    error_message = "Cada worker publica su outbox: si no, sus eventos esperarían al siguiente email."
  }
}

run "specialists_are_internal_and_trust_only_the_orchestrator" {
  command = plan

  assert {
    condition     = alltrue([for name in ["refunds", "creative", "knowledge"] : !azurerm_container_app.service["a2a_${name}"].ingress[0].external_enabled && azurerm_container_app.service["a2a_${name}"].template[0].min_replicas == 0])
    error_message = "Los especialistas solo son alcanzables dentro del entorno y escalan a cero."
  }

  assert {
    condition = alltrue([for name in ["refunds", "creative", "knowledge"] : { for e in azurerm_container_app.service["a2a_${name}"].template[0].container[0].env : e.name => e.value if startswith(e.name, "A2A__") } == {
      A2A__IDENTITY          = "azure"
      A2A__ISSUER            = "https://sts.windows.net/00000000-0000-0000-0000-000000000001/"
      A2A__JWKS_URI          = "https://login.microsoftonline.com/00000000-0000-0000-0000-000000000001/discovery/v2.0/keys"
      A2A__AUDIENCE_TEMPLATE = "api://00000000-0000-0000-0000-000000000001/genaipocs-agents/{specialist}"
      A2A__ALLOWED_CALLERS   = "[\"00000000-0000-0000-0000-0000000000bb\"]"
    }])
    error_message = "Token del tenant, con la audiencia de cada especialista, y solo la identidad del orquestador."
  }

  assert {
    condition     = azurerm_container_app.service["cases_worker"].identity[0].type == "SystemAssigned, UserAssigned" && { for e in azurerm_container_app.service["cases_worker"].template[0].container[0].env : e.name => e.value }["A2A__MANAGED_IDENTITY_CLIENT_ID"] == "00000000-0000-0000-0000-0000000000aa"
    error_message = "El worker de casos pide el token con la identidad del orquestador."
  }

  assert {
    condition     = length([for name, app in azurerm_container_app.service : name if length(app.identity[0].identity_ids == null ? [] : app.identity[0].identity_ids) > 0 && !contains(["cases_worker", "mcp_gateway"], name)]) == 0
    error_message = "Nadie más lleva una identidad que pueda pedir esos tokens."
  }
}

run "cases_worker_calls_every_specialist_by_its_internal_url" {
  command = plan

  assert {
    condition     = jsondecode({ for e in azurerm_container_app.service["cases_worker"].template[0].container[0].env : e.name => e.value }["A2A__URLS"]) == { for name, short in { refunds = "a2aref", creative = "a2acre", knowledge = "a2akno" } : name => "https://${azurerm_container_app.service["a2a_${name}"].name}.internal.ejemplo.swedencentral.azurecontainerapps.io" }
    error_message = "A2A__URLS tiene que apuntar a los nombres reales de los especialistas."
  }

  assert {
    condition     = alltrue([for name in ["triage_worker", "cases_worker", "a2a_refunds", "a2a_creative", "a2a_knowledge"] : { for e in azurerm_container_app.service[name].template[0].container[0].env : e.name => e.value }["TICKETING_API__BASE_URL"] == "https://${azurerm_container_app.service["ticketing_api"].name}.internal.ejemplo.swedencentral.azurecontainerapps.io"])
    error_message = "Sin la dirección explícita, cada agente se llamaría a sí mismo."
  }

  assert {
    condition     = alltrue([for name in ["triage_worker", "cases_worker", "a2a_refunds", "a2a_creative", "a2a_knowledge"] : { for e in azurerm_container_app.service[name].template[0].container[0].env : e.name => e.value }["POSTGRES__USER"] == azurerm_container_app.service[name].name && length(azurerm_container_app.service[name].name) <= 32])
    error_message = "El rol de PostgreSQL se llama como la aplicación, y el nombre cabe en 32 caracteres."
  }
}

run "least_privilege" {
  command = plan

  assert {
    condition     = toset([for name in keys(azurerm_role_assignment.service_foundry_openai) : name if endswith(name, "_worker") || startswith(name, "a2a_")]) == toset(["triage_worker", "a2a_refunds", "a2a_creative", "a2a_knowledge"])
    error_message = "El worker de casos no llama al modelo: no lleva el rol de Foundry."
  }

  assert {
    condition     = toset([for name, app in azurerm_container_app.service : name if contains([for e in app.template[0].container[0].env : e.name], "COSMOS__ENDPOINT") && (endswith(name, "_worker") || startswith(name, "a2a_"))]) == toset(["a2a_refunds", "a2a_knowledge"])
    error_message = "Solo leen la base de conocimiento los especialistas que la usan."
  }

  assert {
    condition     = toset(keys(azurerm_role_assignment.worker_queue)) == toset(["support.emails", "case.triaged.refunds", "case.triaged.creative", "case.triaged.knowledge"]) && toset(keys(azurerm_role_assignment.worker_sender)) == toset(["triage_worker", "cases_worker"])
    error_message = "Cada worker, solo sus colas; los especialistas A2A no tocan Service Bus."
  }
}

run "human_review_adds_its_role_and_queue" {
  command = plan

  variables {
    case_review_enabled = true
  }

  assert {
    condition     = contains(azurerm_container_app.service["cases_worker"].template[0].container[0].args, "review") && contains(keys(azurerm_role_assignment.worker_queue), "case.reviews")
    error_message = "Con la espera humana, el worker de casos aplica sus decisiones."
  }
}

run "agents_need_the_orchestrator_identity" {
  command = plan

  variables {
    a2a_identity_enabled = false
  }

  expect_failures = [terraform_data.agents_requirements]
}

run "agents_need_their_image" {
  command = plan

  variables {
    queue_worker_image = ""
  }

  expect_failures = [terraform_data.agents_requirements, azurerm_container_app.service]
}
