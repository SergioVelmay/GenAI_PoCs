# 14 B.8b: plan simulado (sin credenciales, sin red, sin coste) de ticketing_api, los servidores MCP
# y su gateway en Container Apps: solo el gateway es público, OBO sin secreto con su identidad
# asignada por el usuario, vínculos de identidad como secreto y mínimo privilegio.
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
      id        = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-mcpgw-genaipocs-dev-swc-001"
      client_id = "00000000-0000-0000-0000-0000000000aa"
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
}

run "off_by_default" {
  command = plan

  variables {
    container_apps_enabled = true
    cosmos_enabled         = true
    foundry_enabled        = true
    vector_db_enabled      = true
  }

  assert {
    condition     = length([for name in keys(azurerm_container_app.service) : name if startswith(name, "mcp_") || name == "ticketing_api"]) == 0 && length(azurerm_user_assigned_identity.mcp_gateway) == 0 && output.mcp_gateway_url == null
    error_message = "Sin mcp_apps_enabled no hay ticketing_api, MCP ni identidad."
  }
}

run "gateway_identity_alone_costs_nothing" {
  command = plan

  variables {
    mcp_gateway_identity_enabled = true
  }

  assert {
    condition     = length(azurerm_user_assigned_identity.mcp_gateway) == 1 && azurerm_user_assigned_identity.mcp_gateway[0].tags["layer"] != "ephemeral" && length(azurerm_container_app_environment.main) == 0
    error_message = "La identidad es de la capa base: sobrevive a las sesiones sin crear el entorno."
  }
}

run "only_the_gateway_is_public_and_uses_obo_without_a_secret" {
  command = plan

  variables {
    container_apps_enabled       = true
    cosmos_client_cidr           = ""
    vector_db_client_cidr        = ""
    client_cidrs                 = { casa = "203.0.113.7/32", movil = "198.51.100.9/32" }
    cosmos_enabled               = true
    foundry_enabled              = true
    vector_db_enabled            = true
    observability_enabled        = true
    mcp_apps_enabled             = true
    mcp_gateway_identity_enabled = true
    mcp_gateway_client_id        = "00000000-0000-0000-0000-0000000000bb"
    mcp_demo_customer_id         = "cus_0000001"
  }

  assert {
    condition     = toset(keys(azurerm_container_app.service)) == toset(["edge_api", "retrieval", "retrieval_pg", "ticketing_api", "mcp_catalog", "mcp_ticketing", "mcp_refunds", "mcp_gateway"])
    error_message = "ticketing_api, los tres servidores MCP y el gateway, además de los servicios de la 14 B.8a."
  }

  assert {
    condition     = toset([for name, app in azurerm_container_app.service : name if !app.ingress[0].external_enabled]) == toset(["ticketing_api", "mcp_catalog", "mcp_ticketing", "mcp_refunds"])
    error_message = "ticketing_api (sin autenticación) y los servidores MCP solo se alcanzan desde dentro del entorno."
  }

  assert {
    condition     = { for rule in azurerm_container_app.service["mcp_gateway"].ingress[0].ip_security_restriction : rule.name => rule.ip_address_range } == { casa = "203.0.113.7/32", movil = "198.51.100.9/32" } && length(azurerm_container_app.service["mcp_refunds"].ingress[0].ip_security_restriction) == 0
    error_message = "El gateway, solo para las IPs permitidas; en los internos, la restricción dejaría fuera al propio gateway."
  }

  assert {
    condition = (
      { for name, rule in azurerm_postgresql_flexible_server_firewall_rule.client : name => rule.start_ip_address } == { casa = "203.0.113.7", movil = "198.51.100.9" }
      && toset(azurerm_cosmosdb_account.knowledge[0].ip_range_filter) == toset(["203.0.113.7/32", "198.51.100.9/32"])
    )
    error_message = "client_cidrs: las mismas redes, con su nombre, en PostgreSQL y Cosmos."
  }

  assert {
    condition     = alltrue([for name, app in azurerm_container_app.service : length(app.name) <= 32])
    error_message = "Los nombres caben en los 32 caracteres de Container Apps."
  }

  assert {
    condition = { for name, app in azurerm_container_app.service : name => [app.ingress[0].target_port, app.template[0].container[0].args[0]] if startswith(name, "mcp_") } == {
      mcp_gateway   = [8100, "gateway"]
      mcp_catalog   = [8101, "catalog"]
      mcp_ticketing = [8102, "ticketing"]
      mcp_refunds   = [8103, "refunds"]
    }
    error_message = "Una imagen para los cuatro: cada una arranca su servidor en su puerto (DEFAULT_PORTS)."
  }

  assert {
    condition     = azurerm_container_app.service["mcp_gateway"].identity[0].type == "SystemAssigned, UserAssigned" && azurerm_container_app.service["mcp_ticketing"].identity[0].type == "SystemAssigned"
    error_message = "Solo el gateway lleva la identidad asignada por el usuario (credencial federada del OBO)."
  }

  assert {
    condition = alltrue([for expected in [
      "MCP__EXCHANGER=entra",
      "MCP__ENTRA__MANAGED_IDENTITY_CLIENT_ID=00000000-0000-0000-0000-0000000000aa",
      "MCP__ENTRA__CLIENT_ID=00000000-0000-0000-0000-0000000000bb",
      "MCP__GATEWAY_AUTH__AUDIENCE=api://00000000-0000-0000-0000-000000000001/genaipocs-mcp-gateway",
      "MCP__PUBLIC_URL_TEMPLATE=https://ca-mcpgw-genaipocs-dev-swc-001.ejemplo.swedencentral.azurecontainerapps.io",
      ] : contains([for env in azurerm_container_app.service["mcp_gateway"].template[0].container[0].env : "${env.name}=${coalesce(env.value, "-")}"], expected)
    ])
    error_message = "Gateway: OBO de Entra con la identidad gestionada y su propia audiencia de entrada."
  }

  assert {
    condition     = !anytrue(flatten([for app in azurerm_container_app.service : [for env in app.template[0].container[0].env : endswith(env.name, "CLIENT_SECRET")]]))
    error_message = "Ningún secreto de cliente en Container Apps."
  }

  assert {
    condition = alltrue([for name in ["mcp_gateway", "mcp_catalog", "mcp_ticketing", "mcp_refunds"] :
      [for env in azurerm_container_app.service[name].template[0].container[0].env : env.secret_name if env.name == "MCP__IDENTITY_LINKS"] == ["mcp-identity-links"]
    ])
    error_message = "Los vínculos oid → cliente van como secreto en los cuatro (sin ellos no arrancan)."
  }

  assert {
    condition     = contains([for env in azurerm_container_app.service["mcp_ticketing"].template[0].container[0].env : "${env.name}=${coalesce(env.value, "-")}"], "TICKETING_API__BASE_URL=https://ca-tkt-genaipocs-dev-swc-001.internal.ejemplo.swedencentral.azurecontainerapps.io")
    error_message = "Los MCP llaman a ticketing_api por su URL interna."
  }

  assert {
    condition     = contains([for env in azurerm_container_app.service["ticketing_api"].template[0].container[0].env : "${env.name}=${coalesce(env.value, "-")}"], "POSTGRES__USER=ca-tkt-genaipocs-dev-swc-001") && contains(keys(azurerm_private_endpoint.data), "postgres")
    error_message = "ticketing_api entra en PostgreSQL con el rol de su identidad y por el private endpoint."
  }

  assert {
    condition     = toset(keys(azurerm_role_assignment.service_foundry_openai)) == toset(["edge_api", "retrieval", "retrieval_pg"]) && toset(keys(azurerm_cosmosdb_sql_role_assignment.data)) == toset(["deployer", "app-edge_api", "app-retrieval", "app-retrieval_pg"]) && length(azurerm_role_assignment.service_appinsights) == 8
    error_message = "ticketing_api y los MCP, sin roles de Foundry ni de Cosmos: solo escriben su telemetría."
  }

  assert {
    condition     = alltrue([for name in ["mcp_gateway", "mcp_catalog", "mcp_ticketing", "mcp_refunds"] : azurerm_container_app.service[name].template[0].max_replicas == 1 && azurerm_container_app.service[name].template[0].min_replicas == 0])
    error_message = "MCP con una réplica como máximo: el consentimiento del partner vive en memoria."
  }

  assert {
    condition = alltrue([for name in ["mcp_gateway", "mcp_catalog", "mcp_ticketing", "mcp_refunds"] :
      [for env in azurerm_container_app.service[name].template[0].container[0].env : env.value if env.name == "FASTMCP_STATELESS_HTTP"] == ["true"]
    ])
    error_message = "MCP sin sesiones en memoria: escalar a cero no deja fuera a un cliente conectado."
  }
}

# Arranque en frío: la cadena gateway → MCP → ticketing_api tiene que estar entera encendida; con un
# solo eslabón a cero, la tool vuelve a agotar su tiempo.
run "scales_to_zero_by_default" {
  command = plan

  variables {
    container_apps_enabled       = true
    cosmos_enabled               = true
    foundry_enabled              = true
    vector_db_enabled            = true
    mcp_apps_enabled             = true
    mcp_gateway_identity_enabled = true
    mcp_gateway_client_id        = "00000000-0000-0000-0000-0000000000bb"
    mcp_demo_customer_id         = "cus_0000001"
  }

  assert {
    condition     = alltrue([for app in azurerm_container_app.service : app.template[0].min_replicas == 0])
    error_message = "Por defecto, ningún servicio cobra en reposo."
  }
}

run "one_warm_replica_keeps_the_whole_mcp_chain_on" {
  command = plan

  variables {
    container_apps_enabled       = true
    cosmos_enabled               = true
    foundry_enabled              = true
    vector_db_enabled            = true
    mcp_apps_enabled             = true
    mcp_gateway_identity_enabled = true
    mcp_gateway_client_id        = "00000000-0000-0000-0000-0000000000bb"
    mcp_demo_customer_id         = "cus_0000001"
    mcp_min_replicas             = 1
    observability_enabled        = true # Añade el collector a cada réplica.
  }

  assert {
    condition     = toset([for name, app in azurerm_container_app.service : name if app.template[0].min_replicas == 1]) == toset(["ticketing_api", "mcp_gateway", "mcp_catalog", "mcp_ticketing", "mcp_refunds"])
    error_message = "Los cinco de la cadena encendidos; edge y retrieval siguen a cero (no suman coste)."
  }

  # Base del coste documentado: 3,75 vCPU y 7,5 GiB con el collector de cada réplica.
  assert {
    condition     = sum(flatten([for app in azurerm_container_app.service : [for c in app.template[0].container : c.cpu] if app.template[0].min_replicas == 1])) == 3.75
    error_message = "Cambia el tamaño de las réplicas: recalcular el coste de mcp_min_replicas."
  }
}

run "warm_replicas_are_zero_or_one" {
  command = plan

  variables {
    mcp_min_replicas = 2
  }

  expect_failures = [var.mcp_min_replicas]
}

run "mcp_apps_need_postgres_and_the_gateway_identity" {
  command = plan

  variables {
    container_apps_enabled = true
    cosmos_enabled         = true
    foundry_enabled        = true
    mcp_apps_enabled       = true
  }

  expect_failures = [terraform_data.mcp_requirements]
}

run "customer_id_is_validated" {
  command = plan

  variables {
    mcp_demo_customer_id = "ana@genaipocs.example"
  }

  expect_failures = [var.mcp_demo_customer_id]
}

run "client_cidrs_never_open_to_everyone" {
  command = plan

  variables {
    client_cidrs = { casa = "0.0.0.0/0" }
  }

  expect_failures = [var.client_cidrs]
}
