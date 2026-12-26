# 14 B.8a: plan simulado (sin credenciales, sin red, sin coste) del retrieval contra PostgreSQL y
# AI Search por private endpoints: apagado por defecto, un retrieval por backend, subred propia
# para los endpoints, zonas DNS privadas enlazadas a la VNet y acceso público solo para las IPs
# de quien despliega.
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
    edge_api  = "ghcr.io/genaipocs/genaipocs-edge-api@sha256:1111111111111111111111111111111111111111111111111111111111111111"
    retrieval = "ghcr.io/genaipocs/genaipocs-retrieval@sha256:2222222222222222222222222222222222222222222222222222222222222222"
  }
}

run "no_private_data_without_container_apps" {
  command = plan

  variables {
    vector_db_enabled = true
    search_enabled    = true
  }

  assert {
    condition     = length(azurerm_subnet.data) == 0 && length(azurerm_private_endpoint.data) == 0 && length(azurerm_private_dns_zone.data) == 0 && output.retrieval_pg_principal == null
    error_message = "Sin Container Apps, PostgreSQL y AI Search siguen como en la 14 A: sin subred, endpoints ni zonas."
  }
}

run "one_retrieval_per_backend_through_private_endpoints" {
  command = plan

  variables {
    container_apps_enabled       = true
    cosmos_enabled               = true
    foundry_enabled              = true
    vector_db_enabled            = true
    search_enabled               = true
    vector_db_extra_client_cidrs = ["198.51.100.9/32"]
    search_allowed_cidrs         = ["203.0.113.7/32", "198.51.100.9/32"]
  }

  assert {
    condition     = toset(keys(azurerm_container_app.service)) == toset(["edge_api", "retrieval", "retrieval_pg", "retrieval_search"])
    error_message = "Un retrieval por backend: Cosmos, PostgreSQL y AI Search."
  }

  assert {
    condition     = azurerm_container_app.service["retrieval_pg"].name == "ca-rtvpg-genaipocs-dev-swc-001" && length(azurerm_container_app.service["retrieval_search"].name) <= 32
    error_message = "Nombres CAF de los retrieval nuevos, dentro de los 32 caracteres de Container Apps."
  }

  assert {
    condition     = azurerm_subnet.data[0].address_prefixes == tolist(["10.40.0.32/27"]) && length(azurerm_subnet.data[0].delegation) == 0
    error_message = "Los endpoints van en el segundo /27 de la VNet, sin delegar (la primera es del entorno)."
  }

  assert {
    condition     = azurerm_private_endpoint.data["postgres"].private_service_connection[0].subresource_names == tolist(["postgresqlServer"]) && azurerm_private_endpoint.data["search"].private_service_connection[0].subresource_names == tolist(["searchService"])
    error_message = "Un private endpoint por servicio, con su subrecurso."
  }

  assert {
    condition     = toset([for zone in azurerm_private_dns_zone.data : zone.name]) == toset(["privatelink.postgres.database.azure.com", "privatelink.search.windows.net"]) && length(azurerm_private_dns_zone_virtual_network_link.data) == 2
    error_message = "Zonas DNS privadas de PostgreSQL y AI Search, enlazadas a la VNet."
  }

  assert {
    condition     = alltrue([for env in azurerm_container_app.service["retrieval_pg"].template[0].container[0].env : env.value == "pgvector" if env.name == "RETRIEVAL__BACKEND"]) && contains([for env in azurerm_container_app.service["retrieval_pg"].template[0].container[0].env : "${env.name}=${env.value}"], "POSTGRES__USER=ca-rtvpg-genaipocs-dev-swc-001") && contains([for env in azurerm_container_app.service["retrieval_pg"].template[0].container[0].env : "${env.name}=${env.value}"], "POSTGRES__AUTH=azure")
    error_message = "rtvpg: backend pgvector, rol de su identidad y token de Entra (sin contraseña)."
  }

  assert {
    condition     = contains([for env in azurerm_container_app.service["retrieval_search"].template[0].container[0].env : "${env.name}=${env.value}"], "RETRIEVAL__BACKEND=azure_search") && azurerm_role_assignment.retrieval_search_reader[0].role_definition_name == "Search Index Data Reader"
    error_message = "rtvsrch: backend AI Search y solo lectura del índice."
  }

  assert {
    condition     = azurerm_search_service.main[0].allowed_ips == toset(["203.0.113.7", "198.51.100.9"]) && azurerm_search_service.main[0].network_rule_bypass_option == "AzureServices"
    error_message = "AI Search público solo para quien despliega; los servicios de confianza siguen entrando."
  }

  assert {
    condition     = length(azurerm_postgresql_flexible_server_firewall_rule.client_extra) == 1 && azurerm_postgresql_flexible_server_firewall_rule.client_extra["client-0"].start_ip_address == "198.51.100.9"
    error_message = "Regla de firewall de PostgreSQL para cada red extra de quien despliega."
  }

  assert {
    condition     = output.retrieval_pg_principal.role == "ca-rtvpg-genaipocs-dev-swc-001"
    error_message = "El output da el rol para scripts/grant_postgres_principal.py."
  }
}

run "search_stays_public_without_an_allow_list" {
  command = plan

  variables {
    search_enabled = true
  }

  assert {
    condition     = length(azurerm_search_service.main[0].allowed_ips) == 0 && azurerm_search_service.main[0].network_rule_bypass_option == "None"
    error_message = "Sin search_allowed_cidrs, AI Search queda como antes (14 A)."
  }
}

run "extra_cidrs_reject_the_whole_internet" {
  command = plan

  variables {
    search_allowed_cidrs = ["0.0.0.0/0"]
  }

  expect_failures = [var.search_allowed_cidrs]
}
