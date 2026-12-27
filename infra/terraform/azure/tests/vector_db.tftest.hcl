# Pasada 4.P3: plan simulado (sin credenciales, sin red, sin coste) de PostgreSQL Flexible Server
# para PgRetrieval: solo Entra ID, pgvector y pg_diskann permitidos y firewall para una IP.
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

  mock_resource "azurerm_postgresql_flexible_server" {
    override_during = plan
    defaults = {
      id   = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.DBforPostgreSQL/flexibleServers/psql-genaipocs-dev-swc-001"
      fqdn = "psql-genaipocs-dev-swc-001.postgres.database.azure.com"
    }
  }
}

mock_provider "azapi" {}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000003"
  budget_email    = "alertas@genaipocs.example"
}

run "vector_db_disabled_by_default" {
  command = plan

  assert {
    condition     = length(azurerm_postgresql_flexible_server.vector_db) == 0 && output.vector_db == null
    error_message = "Sin vector_db_enabled no hay servidor ni output."
  }
}

run "vector_db_needs_the_admin_upn" {
  command = plan

  variables {
    vector_db_enabled     = true
    vector_db_client_cidr = "203.0.113.7/32"
  }

  expect_failures = [azurerm_postgresql_flexible_server.vector_db]
}

run "entra_only_server_with_diskann_and_a_single_ip" {
  command = plan

  variables {
    vector_db_enabled              = true
    vector_db_client_cidr          = "203.0.113.0/30"
    vector_db_admin_principal_name = "sergio@genaipocs.example"
  }

  assert {
    condition = (
      azurerm_postgresql_flexible_server.vector_db[0].name == "psql-genaipocs-dev-swc-001"
      && azurerm_postgresql_flexible_server.vector_db[0].version == "17"
      && azurerm_postgresql_flexible_server.vector_db[0].sku_name == "B_Standard_B1ms"
    )
    error_message = "Nombre CAF, PostgreSQL 17 y Burstable B1ms."
  }

  assert {
    condition = (
      one(azurerm_postgresql_flexible_server.vector_db[0].authentication).active_directory_auth_enabled
      && !one(azurerm_postgresql_flexible_server.vector_db[0].authentication).password_auth_enabled
      && azurerm_postgresql_flexible_server_active_directory_administrator.me[0].object_id == "00000000-0000-0000-0000-000000000002"
    )
    error_message = "Solo Entra ID, con quien despliega como administrador."
  }

  assert {
    condition     = azurerm_postgresql_flexible_server_configuration.extensions[0].value == "VECTOR,PG_DISKANN"
    error_message = "pgvector y pg_diskann permitidos en el servidor."
  }

  assert {
    condition = (
      azurerm_postgresql_flexible_server_firewall_rule.client["client"].start_ip_address == "203.0.113.0"
      && azurerm_postgresql_flexible_server_firewall_rule.client["client"].end_ip_address == "203.0.113.3"
    )
    error_message = "El firewall abre solo el rango del CIDR."
  }

  assert {
    condition = (
      output.vector_db.host == "psql-genaipocs-dev-swc-001.postgres.database.azure.com"
      && output.vector_db.user == "sergio@genaipocs.example"
    )
    error_message = "El output da POSTGRES__HOST y POSTGRES__USER."
  }
}

run "server_in_another_region_when_the_group_has_no_capacity" {
  command = plan

  variables {
    vector_db_enabled              = true
    vector_db_location             = "francecentral"
    vector_db_client_cidr          = "203.0.113.7/32"
    vector_db_admin_principal_name = "sergio@genaipocs.example"
  }

  assert {
    condition = (
      azurerm_postgresql_flexible_server.vector_db[0].location == "francecentral"
      && azurerm_postgresql_flexible_server.vector_db[0].name == "psql-genaipocs-dev-frc-001"
      && azurerm_postgresql_flexible_server.vector_db[0].resource_group_name == "rg-genaipocs-dev"
    )
    error_message = "El servidor va a la región pedida, con su abreviatura, en el mismo grupo."
  }
}
