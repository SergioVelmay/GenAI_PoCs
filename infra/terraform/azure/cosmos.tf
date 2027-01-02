# Pasada 4.P5, carril B de retrieval en Cosmos DB for NoSQL: cuenta serverless, base de datos y
# el contenedor de `CosmosVectorStore`/`CosmosRetrieval` (INDEXER__VECTOR_STORE=cosmos,
# RETRIEVAL__BACKEND=cosmos). Desactivado por defecto (cosmos_enabled = false). Coste: serverless,
# sin coste fijo; se paga por RU consumida (~0,25 $ por millón) y por GB almacenado (~0,25 $/mes):
# céntimos con el corpus. Aun así, efímero como el resto de la pasada.
#
# - Sin claves: `local_authentication_enabled = false` (solo Entra ID). Las identidades leen y
#   escriben ítems con el rol de datos "Cosmos DB Built-in Data Contributor" (RBAC del plano de
#   datos de Cosmos, distinto del de Azure). Ese rol no crea contenedores: los crea Terraform.
# - Público solo para `cosmos_client_cidr` (`ip_range_filter`) y, desde la 14 B.5, para la subred de
#   Container Apps (service endpoint).
# - Contenedor con `azapi`: azurerm 4.81 no modela las políticas vectorial y full-text. Las
#   políticas salen de `container_definition` (adapters/cosmos.py) en `cosmos_container.json`
#   (`scripts/provision_cosmos_container.py --write`; un test comprueba que coinciden). La política
#   vectorial es inmutable: cambiarla recrea el contenedor (y hay que reindexar).
# - 14 B.4, capa gratuita (cosmos_free_tier): 1000 RU/s y 25 GB gratis para siempre, una cuenta por
#   suscripción. Solo con throughput aprovisionado (en serverless no existe): la cuenta pierde
#   `EnableServerless` y el contenedor reserva 1000 RU/s, justo lo que cubre la capa. En el
#   contenedor y no en la base de datos: con throughput compartido, Cosmos rechaza el índice
#   vectorial ("Vector Indexing is not supported for shared throughput offer", 14 B.4). Cambiarlo
#   recrea la cuenta (y hay que reindexar).
# - Full-text en español (es-ES): preview; se activa con la capability
#   `EnableNoSQLFullTextSearchPreviewFeatures` (`cosmos_full_text_preview`, con azapi: azurerm no la
#   admite; nombre visto en ejemplos de la comunidad, no en la documentación). La búsqueda vectorial
#   viene activada por defecto en la cuenta.

locals {
  cosmos = var.cosmos_enabled ? 1 : 0
  # Serverless o capa gratuita (aprovisionada): son excluyentes.
  cosmos_capabilities = var.cosmos_free_tier ? [] : ["EnableServerless"]
  cosmos_container    = jsondecode(file("${path.module}/cosmos_container.json"))
  # Identidades con el rol de datos: quien despliega (pruebas e ingesta local) y las que se pasen.
  cosmos_data_principals = var.cosmos_enabled ? merge(
    { deployer = data.azurerm_client_config.current.object_id },
    { for index, principal in var.cosmos_data_principal_ids : "principal-${index}" => principal },
    # 14 B.5: identidades de los servicios en Container Apps (container_apps.tf).
    { for name, app in azurerm_container_app.service : "app-${name}" => app.identity[0].principal_id if local.container_apps[name].knowledge },
  ) : {}
}

resource "azurerm_cosmosdb_account" "knowledge" {
  count                              = local.cosmos
  name                               = "cosmos-${local.caf_suffix}"
  location                           = azurerm_resource_group.main.location
  resource_group_name                = azurerm_resource_group.main.name
  offer_type                         = "Standard"
  kind                               = "GlobalDocumentDB"
  local_authentication_enabled       = false
  access_key_metadata_writes_enabled = false
  public_network_access_enabled      = true
  ip_range_filter                    = local.cosmos_cidrs
  # 14 B.5: además, la subred de Container Apps por service endpoint (sin private endpoint).
  is_virtual_network_filter_enabled = local.apps_env == 1
  minimal_tls_version               = "Tls12"
  free_tier_enabled                 = var.cosmos_free_tier
  tags                              = local.tags

  consistency_policy {
    consistency_level = "Session"
  }

  geo_location {
    location          = azurerm_resource_group.main.location
    failover_priority = 0
  }

  dynamic "virtual_network_rule" {
    for_each = azurerm_subnet.apps[*].id
    content {
      id = virtual_network_rule.value
    }
  }

  dynamic "capabilities" {
    for_each = local.cosmos_capabilities
    content {
      name = capabilities.value
    }
  }

  lifecycle {
    # La capability de la preview la añade azapi (abajo): sin esto, azurerm la quitaría.
    ignore_changes = [capabilities]

    precondition {
      condition     = length(local.cosmos_cidrs) > 0 && alltrue([for cidr in local.cosmos_cidrs : can(cidrhost(cidr, 0)) && cidr != "0.0.0.0/0"])
      error_message = "client_cidrs o cosmos_client_cidr debe tener tu IP pública con máscara (p. ej. 203.0.113.7/32), nunca 0.0.0.0/0."
    }
  }
}

# Full-text en español (preview): azurerm 4.81 valida las capabilities contra una lista cerrada que
# no incluye `EnableNoSQLFullTextSearchPreviewFeatures`, así que se añade por ARM. La lista se
# envía entera (es un PATCH de la propiedad): en serverless, sin `EnableServerless` la cuenta no
# sería válida. azurerm 5.16 sigue sin admitirla.
resource "azapi_update_resource" "cosmos_full_text_preview" {
  count       = var.cosmos_enabled && var.cosmos_full_text_preview ? 1 : 0
  type        = "Microsoft.DocumentDB/databaseAccounts@2026-03-15"
  resource_id = azurerm_cosmosdb_account.knowledge[0].id

  body = {
    properties = {
      capabilities = concat(
        [for name in local.cosmos_capabilities : { name = name }],
        [{ name = "EnableNoSQLFullTextSearchPreviewFeatures" }],
      )
    }
  }
}

# Sin throughput compartido: en serverless no existe y, en la capa gratuita, el índice vectorial lo
# rechaza (las 1000 RU/s van en el contenedor).
resource "azurerm_cosmosdb_sql_database" "genaipocs" {
  count               = local.cosmos
  name                = var.cosmos_database
  resource_group_name = azurerm_resource_group.main.name
  account_name        = azurerm_cosmosdb_account.knowledge[0].name
}

resource "azapi_resource" "cosmos_container" {
  count     = local.cosmos
  type      = "Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2026-03-15"
  name      = var.cosmos_container
  parent_id = azurerm_cosmosdb_sql_database.genaipocs[0].id
  # El índice full-text en español necesita la preview activa antes de crear el contenedor.
  depends_on = [azapi_update_resource.cosmos_full_text_preview]

  body = {
    properties = {
      resource = {
        id = var.cosmos_container
        partitionKey = {
          paths   = [local.cosmos_container.partition_key]
          kind    = "Hash"
          version = 2
        }
        indexingPolicy        = local.cosmos_container.indexing_policy
        vectorEmbeddingPolicy = local.cosmos_container.vector_embedding_policy
        fullTextPolicy        = local.cosmos_container.full_text_policy
      }
      # Capa gratuita: 1000 RU/s dedicadas (serverless no admite throughput).
      options = var.cosmos_free_tier ? { throughput = 1000 } : {}
    }
  }
}

# Rol de datos integrado "Cosmos DB Built-in Data Contributor" (id fijo ...0002) en toda la cuenta.
resource "azurerm_cosmosdb_sql_role_assignment" "data" {
  for_each            = local.cosmos_data_principals
  resource_group_name = azurerm_resource_group.main.name
  account_name        = azurerm_cosmosdb_account.knowledge[0].name
  role_definition_id  = "${azurerm_cosmosdb_account.knowledge[0].id}/sqlRoleDefinitions/00000000-0000-0000-0000-000000000002"
  principal_id        = each.value
  scope               = azurerm_cosmosdb_account.knowledge[0].id
}
