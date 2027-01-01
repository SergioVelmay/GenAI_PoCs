# Pasada 4.P3, carril B de retrieval en Azure: Azure Database for PostgreSQL (Flexible Server)
# con pgvector y DiskANN para `PgRetrieval` (RETRIEVAL__BACKEND=pgvector,
# POSTGRES__VECTOR_INDEX=diskann). Desactivado por defecto (vector_db_enabled = false). Coste:
# Burstable B1ms ~0,02 $/h (~13 $/mes) más 32 GiB de disco (~4 $/mes); se puede parar hasta 7
# días (`az postgres flexible-server stop`), pero el disco se sigue pagando: efímero.
#
# - Solo Entra ID (`password_auth_enabled = false`): ninguna contraseña existe. Administrador =
#   quien despliega; las identidades de las aplicaciones se dan de alta con
#   `pgaadauth_create_principal` (fase 14). El token se pide por conexión (adapters/postgres/auth.py).
# - Público solo para `vector_db_client_cidr` (regla de firewall) y TLS obligatorio
#   (`require_secure_transport` viene activado): no hay red privada hasta la fase 14.
# - Extensiones permitidas en el servidor (`azure.extensions`): `vector` y `pg_diskann`. Se crean
#   en la base de datos con la migración 0003 y `scripts/provision_vector_index.py --index diskann`.

locals {
  vector_db = var.vector_db_enabled ? 1 : 0
  # Otra región si la del grupo no tiene capacidad (14 A.5); el nombre lleva la suya, como AI Search.
  vector_db_location = var.vector_db_location == "" ? var.location : var.vector_db_location
  vector_db_name     = "psql-${local.name}-${local.region_abbr[local.vector_db_location]}-${var.instance}"
}

resource "azurerm_postgresql_flexible_server" "vector_db" {
  count                         = local.vector_db
  name                          = local.vector_db_name
  resource_group_name           = azurerm_resource_group.main.name
  location                      = local.vector_db_location
  version                       = "17"
  sku_name                      = var.vector_db_sku
  storage_mb                    = 32768
  backup_retention_days         = 7
  geo_redundant_backup_enabled  = false
  public_network_access_enabled = true
  tags                          = local.ephemeral_tags

  authentication {
    active_directory_auth_enabled = true
    password_auth_enabled         = false
    tenant_id                     = data.azurerm_client_config.current.tenant_id
  }

  lifecycle {
    # Azure elige la zona si no se indica; sin esto, cada plan querría recrear el servidor.
    ignore_changes = [zone]

    precondition {
      condition     = length(local.vector_db_cidrs) > 0 && alltrue([for cidr in values(local.vector_db_cidrs) : can(cidrhost(cidr, 0)) && cidr != "0.0.0.0/0"])
      error_message = "client_cidrs o vector_db_client_cidr debe tener tu IP pública con máscara (p. ej. 203.0.113.7/32), nunca 0.0.0.0/0."
    }

    precondition {
      condition     = var.vector_db_admin_principal_name != ""
      error_message = "vector_db_admin_principal_name: el UPN (correo) de quien despliega, administrador de Entra ID del servidor."
    }
  }
}

resource "azurerm_postgresql_flexible_server_active_directory_administrator" "me" {
  count               = local.vector_db
  server_name         = azurerm_postgresql_flexible_server.vector_db[0].name
  resource_group_name = azurerm_resource_group.main.name
  tenant_id           = data.azurerm_client_config.current.tenant_id
  object_id           = data.azurerm_client_config.current.object_id
  principal_name      = var.vector_db_admin_principal_name
  principal_type      = "User"
}

resource "azurerm_postgresql_flexible_server_configuration" "extensions" {
  count     = local.vector_db
  name      = "azure.extensions"
  server_id = azurerm_postgresql_flexible_server.vector_db[0].id
  value     = "VECTOR,PG_DISKANN"

  # De una en una: administrador → base de datos → extensiones → reglas → private endpoint. En
  # paralelo, Azure rechazó una regla con `ServerIsBusy` y el `apply` acabó en error (01-01-2027).
  depends_on = [azurerm_postgresql_flexible_server_database.genaipocs]
}

resource "azurerm_postgresql_flexible_server_database" "genaipocs" {
  count     = local.vector_db
  name      = "genaipocs"
  server_id = azurerm_postgresql_flexible_server.vector_db[0].id
  charset   = "UTF8"
  collation = "en_US.utf8"

  # Al destruir, la base de datos antes que el administrador de Entra ID: es el dueño de las tablas
  # (migraciones, indexer) y PostgreSQL no deja borrar un rol con objetos (cierre de la 14 A,
  # 13-12-2026: `AadAuthPrincipalDropFailed` y 30 min de `apply` hasta el timeout de azurerm).
  depends_on = [azurerm_postgresql_flexible_server_active_directory_administrator.me]
}

# 14 B.8a: las otras redes de quien despliega (casa y móvil).
# Una regla por red, con su nombre (casa, movil). Es un rango, no un CIDR: primera y última dirección.
resource "azurerm_postgresql_flexible_server_firewall_rule" "client" {
  for_each         = local.vector_db == 1 ? local.vector_db_cidrs : {}
  name             = each.key
  server_id        = azurerm_postgresql_flexible_server.vector_db[0].id
  start_ip_address = cidrhost(each.value, 0)
  end_ip_address   = cidrhost(each.value, -1)

  depends_on = [azurerm_postgresql_flexible_server_configuration.extensions]
}
