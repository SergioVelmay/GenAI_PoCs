# Fase 14 A: plan simulado (sin credenciales, sin red, sin coste) del guardián de workspaces. Con
# dos suscripciones (14 A con créditos y 14 B personal), cada una tiene su workspace y su
# `<workspace>.tfvars`; si no coinciden, el plan falla antes de proponer cambios sobre la otra.
# `terraform test` corre en el workspace `default`.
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
}

mock_provider "azapi" {}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000003"
  budget_email    = "alertas@genaipocs.example"
}

run "workspace_matches_by_default" {
  command = plan

  assert {
    condition     = azurerm_resource_group.main.tags.workspace == "default"
    error_message = "Los recursos llevan la etiqueta del workspace del que salen."
  }

  assert {
    condition     = azurerm_consumption_budget_resource_group.monthly.time_grain == "Monthly"
    error_message = "El presupuesto cuenta por mes natural salvo que se pida BillingMonth."
  }
}

run "tfvars_of_another_workspace_fails" {
  command = plan

  variables {
    workspace = "creditos"
  }

  expect_failures = [azurerm_resource_group.main]
}

run "budget_follows_billing_period" {
  command = plan

  variables {
    budget_time_grain = "BillingMonth"
  }

  assert {
    condition     = azurerm_consumption_budget_resource_group.monthly.time_grain == "BillingMonth"
    error_message = "budget_time_grain llega al presupuesto."
  }
}

run "base_budget_off_by_default" {
  command = plan

  assert {
    condition     = length(azurerm_consumption_budget_subscription.base) == 0
    error_message = "Sin base_budget_limit_eur no hay presupuesto de la capa base (la 14 A no lo tiene)."
  }
}

run "base_budget_counts_only_the_base_layer" {
  # Fase 14 B.1: 1 € por periodo para lo que se queda entre sesiones, en toda la suscripción.
  command = plan

  variables {
    base_budget_limit_eur = 1
  }

  assert {
    condition = (
      azurerm_consumption_budget_subscription.base[0].amount == 1
      && azurerm_consumption_budget_subscription.base[0].subscription_id == "/subscriptions/00000000-0000-0000-0000-000000000003"
    )
    error_message = "El presupuesto de la capa base es de la suscripción, no del grupo."
  }

  assert {
    condition = anytrue([
      for f in azurerm_consumption_budget_subscription.base[0].filter : anytrue([
        for t in f.tag : t.name == "layer" && tolist(t.values) == tolist(["base"])
      ])
    ])
    error_message = "Filtra por la etiqueta layer = base: lo efímero cuenta en el presupuesto de la fase."
  }
}

run "unknown_time_grain_is_rejected" {
  command = plan

  variables {
    budget_time_grain = "Weekly"
  }

  expect_failures = [var.budget_time_grain]
}
