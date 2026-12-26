# 14 B.5: plan simulado (sin credenciales, sin red, sin coste) de los servicios en Container Apps:
# desactivados por defecto, VNet con service endpoint a Cosmos, escala a cero, identidad con sus
# roles, collector sidecar solo con observabilidad y entrada limitada a las IPs permitidas.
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
}

mock_provider "azapi" {}

variables {
  subscription_id    = "00000000-0000-0000-0000-000000000003"
  budget_email       = "alertas@genaipocs.example"
  cosmos_client_cidr = "203.0.113.7/32"
  container_images = {
    edge_api  = "ghcr.io/genaipocs/genaipocs-edge-api@sha256:1111111111111111111111111111111111111111111111111111111111111111"
    retrieval = "ghcr.io/genaipocs/genaipocs-retrieval@sha256:2222222222222222222222222222222222222222222222222222222222222222"
  }
}

run "container_apps_disabled_by_default" {
  command = plan

  assert {
    condition     = length(azurerm_container_app.service) == 0 && length(azurerm_container_app_environment.main) == 0 && length(azurerm_virtual_network.apps) == 0 && output.container_apps == null
    error_message = "Sin container_apps_enabled no hay entorno, VNet ni aplicaciones."
  }
}

run "services_scale_to_zero_in_a_vnet_with_cosmos_service_endpoint" {
  command = plan

  variables {
    container_apps_enabled       = true
    cosmos_enabled               = true
    foundry_enabled              = true
    container_apps_allowed_cidrs = ["203.0.113.7/32"]
  }

  assert {
    condition     = toset(keys(azurerm_container_app.service)) == toset(["edge_api", "retrieval"])
    error_message = "Dos servicios: edge_api y retrieval (los MCP van en la 14 B.7)."
  }

  assert {
    condition     = alltrue([for app in azurerm_container_app.service : app.template[0].min_replicas == 0 && app.workload_profile_name == "Consumption"])
    error_message = "Escala a cero en el perfil Consumption."
  }

  assert {
    condition     = azurerm_subnet.apps[0].address_prefixes[0] == "10.40.0.0/27" && azurerm_subnet.apps[0].delegation[0].service_delegation[0].name == "Microsoft.App/environments" && azurerm_subnet.apps[0].service_endpoint[0].service == "Microsoft.AzureCosmosDB"
    error_message = "Subred /27 delegada a Container Apps con service endpoint de Cosmos DB."
  }

  assert {
    condition     = [for wp in azurerm_container_app_environment.main[0].workload_profile : wp.workload_profile_type] == ["Consumption"] && azurerm_container_app_environment.main[0].logs_destination == null
    error_message = "Entorno con workload profiles (solo Consumption) y, sin observabilidad, sin Log Analytics."
  }

  assert {
    condition     = azurerm_cosmosdb_account.knowledge[0].is_virtual_network_filter_enabled && length(azurerm_cosmosdb_account.knowledge[0].virtual_network_rule) == 1 && contains(azurerm_cosmosdb_account.knowledge[0].ip_range_filter, "203.0.113.7/32")
    error_message = "Cosmos admite la subred por service endpoint y sigue admitiendo la IP de quien despliega."
  }

  assert {
    condition     = toset(keys(azurerm_cosmosdb_sql_role_assignment.data)) == toset(["deployer", "app-edge_api", "app-retrieval"])
    error_message = "Rol de datos de Cosmos para quien despliega y para la identidad de cada servicio."
  }

  assert {
    condition     = length(azurerm_role_assignment.service_foundry_openai) == 2 && length(azurerm_role_assignment.service_appinsights) == 0
    error_message = "Cognitive Services OpenAI User para cada servicio; sin observabilidad, sin rol de App Insights."
  }

  assert {
    condition     = alltrue([for app in azurerm_container_app.service : length(app.template[0].container) == 1 && app.ingress[0].ip_security_restriction[0].ip_address_range == "203.0.113.7/32" && !app.ingress[0].allow_insecure_connections])
    error_message = "Sin observabilidad no hay sidecar; HTTPS y entrada solo para las IPs permitidas."
  }

  assert {
    condition     = azurerm_container_app.service["edge_api"].template[0].container[0].args == tolist(["--forwarded-allow-ips", "100.100.0.0/17"])
    error_message = "El edge solo confía en X-Forwarded-For de Envoy (rango reservado del entorno, medido en la 14 B.5)."
  }

  assert {
    condition = alltrue([
      for env in azurerm_container_app.service["edge_api"].template[0].container[0].env :
      env.value == "disabled" if env.name == "EDGE__CASES_BACKEND"
    ]) && contains([for env in azurerm_container_app.service["retrieval"].template[0].container[0].env : "${env.name}=${env.value}"], "RETRIEVAL__BACKEND=cosmos")
    error_message = "Edge sin casos (PostgreSQL en la 14 B.8) y retrieval contra Cosmos."
  }
}

run "collector_sidecar_with_observability" {
  command = plan

  variables {
    container_apps_enabled = true
    cosmos_enabled         = true
    foundry_enabled        = true
    observability_enabled  = true
  }

  assert {
    condition     = alltrue([for app in azurerm_container_app.service : length(app.template[0].container) == 2 && app.template[0].container[1].name == "otel-collector" && app.template[0].container[1].args == tolist(["--config=env:OTELCOL_CONFIG"])])
    error_message = "Con observabilidad, cada servicio lleva el collector como sidecar con la configuración en una variable."
  }

  assert {
    condition     = length(azurerm_role_assignment.service_appinsights) == 2 && azurerm_container_app_environment.main[0].logs_destination == "azure-monitor" && toset([for log in azurerm_monitor_diagnostic_setting.apps_env[0].enabled_log : log.category]) == toset(["ContainerAppConsoleLogs", "ContainerAppSystemLogs"])
    error_message = "Monitoring Metrics Publisher para cada identidad y logs del entorno por Azure Monitor (el workspace no admite su clave compartida)."
  }

  assert {
    condition     = contains([for env in azurerm_container_app.service["edge_api"].template[0].container[0].env : "${env.name}=${env.value}"], "TELEMETRY__EXPORTER=otlp")
    error_message = "Los servicios exportan por OTLP al sidecar."
  }
}

run "container_apps_need_cosmos_and_foundry" {
  command = plan

  variables {
    container_apps_enabled = true
  }

  expect_failures = [azurerm_container_app.service]
}

run "queue_workers_share_the_environment" {
  command = plan

  variables {
    queue_workers_enabled = true
    queue_worker_image    = "ghcr.io/genaipocs/genaipocs-agents@sha256:3333333333333333333333333333333333333333333333333333333333333333"
  }

  assert {
    condition     = length(azurerm_container_app_environment.main) == 1 && length(azurerm_container_app.service) == 0 && azurerm_container_app.triage_worker[0].workload_profile_name == "Consumption"
    error_message = "Los workers usan el mismo entorno (y su VNet) sin los servicios."
  }
}
