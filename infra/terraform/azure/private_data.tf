# 14 B.8a: el servicio de retrieval en Container Apps contra PostgreSQL Flexible (pgvector y
# DiskANN) y contra AI Search, por private endpoints. Capa efímera, como el resto de la VNet.
#
# - Por qué private endpoints: ni Flexible Server ni AI Search admiten service endpoints (Cosmos
#   sí, 14 B.5), y las IPs de salida del entorno no son fijas. Un private endpoint pone una IP
#   privada de la VNet delante de cada servicio y la zona DNS privada hace que su nombre público
#   resuelva a esa IP solo desde la VNet. Decisión de Sergio (26-12-2026) frente a un NAT gateway
#   con IP fija (~0,04 €/h y tráfico por Internet) o abrirlos a cualquier servicio de Azure.
# - El acceso público sigue, pero solo para las IPs de quien despliega (migraciones, indexación y
#   evals desde el portátil): reglas de firewall de PostgreSQL y `allowed_ips` de AI Search.
# - Un retrieval por backend (`rtvpg` y `rtvsrch`), además del de Cosmos: las tres bases con la
#   misma imagen, los mismos embeddings y el mismo golden (`rag_evals.deployed_eval`).
# - PostgreSQL solo con Entra ID: la identidad de `rtvpg` se da de alta como rol de solo lectura
#   con `scripts/grant_postgres_principal.py` (lo ejecuta el administrador de Entra; Terraform no
#   ejecuta SQL). AI Search: `Search Index Data Reader` para la identidad de `rtvsrch`.
# Coste: cada private endpoint ~0,01 $/h y cada zona DNS privada ~0,50 $/mes (céntimos por sesión).
locals {
  retrieval_pg_on     = local.container_apps_on && var.vector_db_enabled
  retrieval_search_on = local.container_apps_on && var.search_enabled
  private_data        = local.retrieval_pg_on || local.retrieval_search_on ? 1 : 0
  # Segundo /27 de la VNet: los private endpoints no caben en la subred delegada al entorno.
  data_subnet_cidr = cidrsubnet(var.container_apps_vnet_cidr, 27 - tonumber(split("/", var.container_apps_vnet_cidr)[1]), 1)
  # Rol de PostgreSQL de la identidad de rtvpg: el nombre de la aplicación (el de su identidad).
  retrieval_pg_role = "ca-rtvpg-${local.caf_suffix}"
  private_retrieval_apps = merge(
    local.retrieval_pg_on ? {
      retrieval_pg = merge(local.public_service, {
        short = "rtvpg"
        image = var.container_images.retrieval
        cpu   = 0.5
        args  = []
        env = {
          RETRIEVAL__BACKEND = "pgvector"
          # El nombre público: desde la VNet resuelve a la IP del private endpoint.
          POSTGRES__HOST         = try(azurerm_postgresql_flexible_server.vector_db[0].fqdn, "")
          POSTGRES__PORT         = "5432"
          POSTGRES__DATABASE     = "genaipocs"
          POSTGRES__USER         = local.retrieval_pg_role
          POSTGRES__AUTH         = "azure"
          POSTGRES__SSL          = "require"
          POSTGRES__VECTOR_INDEX = var.vector_db_vector_index
        }
      })
    } : {},
    local.retrieval_search_on ? {
      retrieval_search = merge(local.public_service, {
        short = "rtvsrch"
        image = var.container_images.retrieval
        cpu   = 0.5
        args  = []
        env = {
          RETRIEVAL__BACKEND     = "azure_search"
          AZURE_SEARCH__ENDPOINT = "https://${local.search_name}.search.windows.net"
        }
      })
    } : {},
  )
  private_endpoints = merge(
    local.retrieval_pg_on ? {
      postgres = {
        resource_id = try(azurerm_postgresql_flexible_server.vector_db[0].id, "")
        subresource = "postgresqlServer"
        zone        = "privatelink.postgres.database.azure.com"
      }
    } : {},
    local.retrieval_search_on ? {
      search = {
        resource_id = try(azurerm_search_service.main[0].id, "")
        subresource = "searchService"
        zone        = "privatelink.search.windows.net"
      }
    } : {},
  )
}

resource "azurerm_subnet" "data" {
  count                = local.private_data
  name                 = "snet-data"
  resource_group_name  = azurerm_resource_group.main.name
  virtual_network_name = azurerm_virtual_network.apps[0].name
  address_prefixes     = [local.data_subnet_cidr]
}

resource "azurerm_private_dns_zone" "data" {
  for_each            = local.private_endpoints
  name                = each.value.zone
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.ephemeral_tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "data" {
  for_each            = local.private_endpoints
  name                = "link-${each.key}"
  private_dns_zone_id = azurerm_private_dns_zone.data[each.key].id
  virtual_network_id  = azurerm_virtual_network.apps[0].id
  tags                = local.ephemeral_tags
}

# En la región de la VNet; el servicio puede estar en otra (AI Search en francecentral).
resource "azurerm_private_endpoint" "data" {
  for_each            = local.private_endpoints
  name                = "pe-${each.key}-${local.caf_suffix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  subnet_id           = azurerm_subnet.data[0].id
  tags                = local.ephemeral_tags

  private_service_connection {
    name                           = "psc-${each.key}"
    private_connection_resource_id = each.value.resource_id
    subresource_names              = [each.value.subresource]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "default"
    private_dns_zone_ids = [azurerm_private_dns_zone.data[each.key].id]
  }

  # También ocupa el servidor de PostgreSQL mientras se aprueba la conexión (vector_db.tf).
  depends_on = [azurerm_postgresql_flexible_server_firewall_rule.client]
}

# rtvsrch lee el índice con su identidad (sin claves: local_authentication_enabled = false).
resource "azurerm_role_assignment" "retrieval_search_reader" {
  count                = local.retrieval_search_on ? 1 : 0
  scope                = azurerm_search_service.main[0].id
  role_definition_name = "Search Index Data Reader"
  principal_id         = azurerm_container_app.service["retrieval_search"].identity[0].principal_id
}
