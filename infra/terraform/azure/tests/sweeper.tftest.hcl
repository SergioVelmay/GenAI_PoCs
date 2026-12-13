# 14 A.9: plan simulado (sin credenciales, sin red, sin coste) de la red de seguridad de costes:
# etiquetas de capa y caducidad, y la Function App del barrido con su rol propio.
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

  mock_resource "azurerm_resource_group" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev"
    }
  }

  mock_resource "azurerm_storage_account" {
    override_during = plan
    defaults = {
      id                    = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.Storage/storageAccounts/stswp"
      primary_blob_endpoint = "https://stswp.blob.core.windows.net/"
    }
  }

  mock_resource "azurerm_user_assigned_identity" {
    override_during = plan
    defaults = {
      id           = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-swp"
      principal_id = "00000000-0000-0000-0000-0000000000bb"
      client_id    = "00000000-0000-0000-0000-0000000000cc"
    }
  }

  mock_resource "azurerm_role_definition" {
    override_during = plan
    defaults = {
      role_definition_resource_id = "/subscriptions/00000000-0000-0000-0000-000000000003/providers/Microsoft.Authorization/roleDefinitions/00000000-0000-0000-0000-0000000000dd"
    }
  }
}

mock_provider "azapi" {}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000003"
  budget_email    = "alertas@genaipocs.example"
}

run "base_and_ephemeral_layers" {
  command = plan

  variables {
    search_enabled                 = true
    vector_db_enabled              = true
    vector_db_client_cidr          = "203.0.113.7/32"
    vector_db_admin_principal_name = "admin@genaipocs.example"
    ephemeral_expires_on           = "2026-12-12T18:00:00Z"
  }

  assert {
    condition     = azurerm_resource_group.main.tags["layer"] == "base" && !contains(keys(azurerm_resource_group.main.tags), "expires_on")
    error_message = "El grupo y el resto de la capa base llevan layer = base y nunca caducidad."
  }

  assert {
    condition     = azurerm_servicebus_namespace.main.tags["layer"] == "base"
    error_message = "Service Bus Basic es capa base (coste 0 en reposo)."
  }

  assert {
    condition = alltrue([
      azurerm_search_service.main[0].tags["layer"] == "ephemeral",
      azurerm_search_service.main[0].tags["expires_on"] == "2026-12-12T18:00:00Z",
      azurerm_postgresql_flexible_server.vector_db[0].tags["layer"] == "ephemeral",
    ])
    error_message = "AI Search y PostgreSQL son efímeros y llevan su caducidad."
  }

  assert {
    condition     = length(azurerm_function_app_flex_consumption.sweeper) == 0
    error_message = "El barrido está desactivado por defecto."
  }
}

run "ephemeral_without_expiry_has_no_tag" {
  command = plan

  variables {
    search_enabled = true
  }

  assert {
    condition     = !contains(keys(azurerm_search_service.main[0].tags), "expires_on")
    error_message = "Sin ephemeral_expires_on no hay etiqueta (y el barrido lo trata como caducado)."
  }
}

run "sweeper_defaults_to_a_dry_run_with_a_narrow_role" {
  command = plan

  variables {
    sweeper_enabled = true
  }

  assert {
    condition     = azurerm_function_app_flex_consumption.sweeper[0].app_settings["SWEEPER__APPLY"] == "false"
    error_message = "El barrido nace en simulacro: borrar exige sweeper_apply = true."
  }

  assert {
    condition = alltrue([
      azurerm_function_app_flex_consumption.sweeper[0].app_settings["SWEEPER__KILL_RATIO"] == "0.9",
      azurerm_function_app_flex_consumption.sweeper[0].app_settings["SWEEPER__BUDGET_NAME"] == "budget-genaipocs-dev",
      azurerm_function_app_flex_consumption.sweeper[0].app_settings["SWEEPER__RESOURCE_GROUP"] == "rg-genaipocs-dev",
      azurerm_function_app_flex_consumption.sweeper[0].app_settings["SWEEPER_SCHEDULE"] == "0 0 * * * *",
      azurerm_function_app_flex_consumption.sweeper[0].app_settings["AzureWebJobsStorage"] == "",
    ])
    error_message = "La app lee el grupo, el presupuesto, el umbral y el horario de Terraform."
  }

  assert {
    condition = alltrue([
      contains(azurerm_role_definition.sweeper[0].permissions[0].not_actions, "Microsoft.Authorization/*"),
      contains(azurerm_role_definition.sweeper[0].permissions[0].not_actions, "Microsoft.Resources/subscriptions/resourceGroups/delete"),
      !contains(azurerm_role_definition.sweeper[0].permissions[0].actions, "*"),
    ])
    error_message = "El rol del barrido no toca permisos, bloqueos ni el grupo, y no puede escribir."
  }

  assert {
    condition     = azurerm_function_app_flex_consumption.sweeper[0].tags["layer"] == "base" && azurerm_storage_account.sweeper[0].tags["layer"] == "base"
    error_message = "El barrido es capa base: no se borra a sí mismo."
  }

  assert {
    condition     = azurerm_storage_account.sweeper[0].shared_access_key_enabled == false
    error_message = "Storage del barrido sin claves."
  }
}

run "kill_ratio_out_of_range_fails" {
  command = plan

  variables {
    sweeper_budget_kill_ratio = 0
  }

  expect_failures = [var.sweeper_budget_kill_ratio]
}

run "expiry_without_zone_fails" {
  command = plan

  variables {
    ephemeral_expires_on = "2026-12-12T18:00:00"
  }

  expect_failures = [var.ephemeral_expires_on]
}
