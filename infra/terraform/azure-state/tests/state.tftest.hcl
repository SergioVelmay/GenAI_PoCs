# Fase 14 B.1: plan simulado (sin credenciales, sin red, sin coste) del Storage del estado remoto.
#
#   terraform test   (en infra/terraform/azure-state; lo ejecuta la CI)

mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = {
      tenant_id       = "00000000-0000-0000-0000-000000000001"
      object_id       = "00000000-0000-0000-0000-000000000002"
      subscription_id = "00000000-0000-0000-0000-000000000003"
    }
  }
}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000003"
}

run "state_storage_without_keys" {
  command = plan

  assert {
    condition     = azurerm_storage_account.state.name == "stgenaipocsdevtfswc002"
    error_message = "Nombre CAF con la instancia de la 14 B; debe coincidir con backend.hcl."
  }

  assert {
    condition = (
      azurerm_storage_account.state.shared_access_key_enabled == false
      && azurerm_storage_account.state.default_to_oauth_authentication == true
      && azurerm_storage_account.state.allow_nested_items_to_be_public == false
    )
    error_message = "El estado solo se lee con Entra ID: sin claves de cuenta, sin SAS y sin acceso público."
  }

  assert {
    condition     = azurerm_storage_account.state.blob_properties[0].versioning_enabled == true
    error_message = "Cada apply deja una versión del estado para poder volver atrás."
  }

  assert {
    condition     = azurerm_storage_account.state.tags.layer == "base"
    error_message = "El estado es capa base: el barrido no lo borra y cuenta en el presupuesto de 1 €."
  }

  assert {
    condition     = length(azurerm_role_assignment.state_writers) == 1
    error_message = "Por defecto, solo quien aplica escribe el estado."
  }
}

run "extra_writers_get_the_role" {
  command = plan

  variables {
    state_writers = ["00000000-0000-0000-0000-000000000009"]
  }

  assert {
    condition     = length(azurerm_role_assignment.state_writers) == 2
    error_message = "Cada identidad de state_writers recibe Storage Blob Data Contributor."
  }
}
