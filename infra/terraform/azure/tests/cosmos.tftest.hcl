# Pasada 4.P5: plan simulado (sin credenciales, sin red, sin coste) de Cosmos DB for NoSQL para
# CosmosRetrieval: serverless, solo Entra ID, contenedor con las políticas de container_definition
# (azapi) y rol de datos para quien despliega.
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
}

mock_provider "azapi" {}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000003"
  budget_email    = "alertas@genaipocs.example"
}

run "cosmos_disabled_by_default" {
  command = plan

  assert {
    condition     = length(azurerm_cosmosdb_account.knowledge) == 0 && output.cosmos == null
    error_message = "Sin cosmos_enabled no hay cuenta ni output."
  }
}

run "cosmos_needs_a_client_ip" {
  command = plan

  variables {
    cosmos_enabled     = true
    cosmos_client_cidr = "0.0.0.0/0"
  }

  expect_failures = [azurerm_cosmosdb_account.knowledge]
}

run "free_tier_is_provisioned_with_1000_rus_in_the_container" {
  command = plan

  variables {
    cosmos_enabled     = true
    cosmos_client_cidr = "203.0.113.7/32"
    cosmos_free_tier   = true
  }

  assert {
    condition     = azurerm_cosmosdb_account.knowledge[0].free_tier_enabled && length(azurerm_cosmosdb_account.knowledge[0].capabilities) == 0
    error_message = "Capa gratuita: free_tier_enabled y sin EnableServerless (son excluyentes)."
  }

  assert {
    condition     = azapi_resource.cosmos_container[0].body.properties.options.throughput == 1000
    error_message = "El contenedor reserva exactamente las 1000 RU/s de la capa gratuita (el índice vectorial no admite throughput compartido en la base de datos)."
  }

  assert {
    condition     = [for capability in azapi_update_resource.cosmos_full_text_preview[0].body.properties.capabilities : capability.name] == ["EnableNoSQLFullTextSearchPreviewFeatures"]
    error_message = "El PATCH de la preview no vuelve a poner EnableServerless en la capa gratuita."
  }
}

run "serverless_by_default_without_shared_throughput" {
  command = plan

  variables {
    cosmos_enabled     = true
    cosmos_client_cidr = "203.0.113.7/32"
  }

  assert {
    # throughput es opcional y calculado: con el proveedor simulado sale un valor inventado, así que
    # se comprueba la capability (serverless no admite throughput).
    condition     = !azurerm_cosmosdb_account.knowledge[0].free_tier_enabled && [for capability in azurerm_cosmosdb_account.knowledge[0].capabilities : capability.name] == ["EnableServerless"]
    error_message = "Por defecto, serverless (lo de la 14 A): sin capa gratuita y con EnableServerless."
  }

  assert {
    condition     = [for capability in azapi_update_resource.cosmos_full_text_preview[0].body.properties.capabilities : capability.name] == ["EnableServerless", "EnableNoSQLFullTextSearchPreviewFeatures"]
    error_message = "En serverless, el PATCH envía la lista entera con EnableServerless."
  }
}

run "serverless_entra_only_account_with_the_python_policies" {
  command = plan

  variables {
    cosmos_enabled            = true
    cosmos_client_cidr        = "203.0.113.7/32"
    cosmos_data_principal_ids = ["00000000-0000-0000-0000-0000000000aa"]
  }

  assert {
    condition = (
      azurerm_cosmosdb_account.knowledge[0].name == "cosmos-genaipocs-dev-swc-001"
      && !azurerm_cosmosdb_account.knowledge[0].local_authentication_enabled
      && !azurerm_cosmosdb_account.knowledge[0].access_key_metadata_writes_enabled
      && azurerm_cosmosdb_account.knowledge[0].ip_range_filter == toset(["203.0.113.7/32"])
    )
    error_message = "Nombre CAF, solo Entra ID (sin claves) y acceso para una IP."
  }

  assert {
    condition = (
      [for capability in azurerm_cosmosdb_account.knowledge[0].capabilities : capability.name] == ["EnableServerless"]
      && [for capability in azapi_update_resource.cosmos_full_text_preview[0].body.properties.capabilities : capability.name] == ["EnableServerless", "EnableNoSQLFullTextSearchPreviewFeatures"]
    )
    error_message = "Serverless y, por ARM, full-text en español (preview) sin perder serverless."
  }

  # El contrato con Python: las políticas del contenedor son las de container_definition.
  assert {
    condition = (
      azapi_resource.cosmos_container[0].body.properties.resource.vectorEmbeddingPolicy == jsondecode(file("cosmos_container.json")).vector_embedding_policy
      && azapi_resource.cosmos_container[0].body.properties.resource.indexingPolicy.vectorIndexes[0].type == "diskANN"
      && azapi_resource.cosmos_container[0].body.properties.resource.fullTextPolicy.fullTextPaths[0].language == "es-ES"
      && azapi_resource.cosmos_container[0].body.properties.resource.partitionKey.paths == ["/document_id"]
    )
    error_message = "Contenedor con las políticas de cosmos_container.json y partición por documento."
  }

  assert {
    condition = (
      length(azurerm_cosmosdb_sql_role_assignment.data) == 2
      && azurerm_cosmosdb_sql_role_assignment.data["deployer"].principal_id == "00000000-0000-0000-0000-000000000002"
      && endswith(azurerm_cosmosdb_sql_role_assignment.data["principal-0"].role_definition_id, "/sqlRoleDefinitions/00000000-0000-0000-0000-000000000002")
    )
    error_message = "Rol de datos (Built-in Data Contributor) para quien despliega y las identidades indicadas."
  }

  assert {
    condition = (
      output.cosmos.endpoint == "https://cosmos-genaipocs-dev-swc-001.documents.azure.com:443/"
      && output.cosmos.database == "genaipocs"
      && output.cosmos.container == "knowledge"
    )
    error_message = "El output da COSMOS__ENDPOINT, COSMOS__DATABASE y COSMOS__CONTAINER."
  }
}

run "english_only_without_the_preview" {
  command = plan

  variables {
    cosmos_enabled           = true
    cosmos_client_cidr       = "203.0.113.7/32"
    cosmos_full_text_preview = false
  }

  assert {
    condition     = length(azapi_update_resource.cosmos_full_text_preview) == 0
    error_message = "Sin la preview, la cuenta se queda solo en serverless."
  }
}

run "extra_client_cidrs_join_the_ip_filter" {
  command = plan

  variables {
    cosmos_enabled            = true
    cosmos_client_cidr        = "203.0.113.7/32"
    cosmos_extra_client_cidrs = ["198.51.100.9/32"]
  }

  assert {
    condition     = azurerm_cosmosdb_account.knowledge[0].ip_range_filter == toset(["203.0.113.7/32", "198.51.100.9/32"])
    error_message = "14 B.5: las IPs adicionales (otra red de quien despliega) se suman a la principal."
  }
}
