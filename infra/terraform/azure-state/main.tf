# Fase 14 B.1: estado remoto de Terraform en Azure (equivale a S3 con bloqueo en AWS y a Cloud
# Storage en GCP). Un contenedor de Blob guarda un fichero por módulo y workspace; el bloqueo es un
# *lease* sobre el blob, así que dos `apply` a la vez fallan en lugar de pisarse.
#
# Módulo aparte de `azure` a propósito:
# - `azure` se destruye entero si hace falta; el estado tiene que sobrevivirle.
# - Los worktrees no comparten el estado local: con el remoto, cualquier carpeta ve el mismo.
#
# Coste: Storage LRS con unos KB (céntimos al año) y operaciones de lectura y escritura en cada
# `plan`. Capa base (`layer = "base"`): el barrido nunca lo toca y cuenta en el presupuesto de 1 €.

locals {
  name = "${var.project}-${var.environment}"
  tags = {
    project     = var.project
    environment = var.environment
    managed_by  = "terraform"
    layer       = "base"
    purpose     = "tfstate"
  }
  region_abbr = {
    swedencentral = "swc"
    westeurope    = "weu"
    northeurope   = "neu"
    spaincentral  = "spc"
    francecentral = "frc"
  }
  # Storage: sin guiones y 24 caracteres como máximo (stgenaipocsdevtfswc002 = 22).
  storage_name = "st${var.project}${var.environment}tf${local.region_abbr[var.location]}${var.instance}"
}

data "azurerm_client_config" "current" {}

resource "azurerm_resource_group" "state" {
  name     = "rg-${local.name}-tfstate"
  location = var.location
  tags     = local.tags
}

resource "azurerm_storage_account" "state" {
  name                     = local.storage_name
  resource_group_name      = azurerm_resource_group.state.name
  location                 = azurerm_resource_group.state.location
  account_tier             = "Standard"
  account_replication_type = "LRS" # El estado se puede reconstruir con import; GRS no compensa.
  min_tls_version          = "TLS1_2"
  # Solo Entra ID: ni claves de cuenta ni SAS. El backend usa `use_azuread_auth = true`.
  shared_access_key_enabled       = false
  default_to_oauth_authentication = true
  allow_nested_items_to_be_public = false
  tags                            = local.tags

  blob_properties {
    # Cada `apply` deja una versión: si un estado se corrompe, se vuelve a la anterior.
    versioning_enabled = true
    delete_retention_policy {
      days = 7
    }
    container_delete_retention_policy {
      days = 7
    }
  }

  lifecycle {
    # Borrar el estado deja la nube sin dueño en Terraform: nunca con un `destroy` sin querer.
    prevent_destroy = true

    precondition {
      condition     = length(local.storage_name) <= 24
      error_message = "El nombre del Storage pasa de 24 caracteres: ${local.storage_name}."
    }
  }
}

resource "azurerm_storage_container" "state" {
  name                  = "tfstate"
  storage_account_id    = azurerm_storage_account.state.id # plano de gestión (ARM), sin claves
  container_access_type = "private"
}

# Leer y escribir blobs con Entra ID: quien aplica y, si se añaden, otras identidades.
resource "azurerm_role_assignment" "state_writers" {
  for_each             = toset(concat([data.azurerm_client_config.current.object_id], var.state_writers))
  scope                = azurerm_storage_account.state.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = each.value
}
