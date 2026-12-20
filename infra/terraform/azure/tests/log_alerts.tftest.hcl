# Cierre de la 14 A: frecuencia de las alertas de log (cobran por evaluación); 14 B.2: detrás de
# su propio interruptor. Plan simulado, sin credenciales, red ni coste.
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

  mock_resource "azurerm_application_insights" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-test/providers/Microsoft.Insights/components/appi-test"
    }
  }

  mock_resource "azurerm_monitor_action_group" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-test/providers/Microsoft.Insights/actionGroups/ag-test"
    }
  }
}

mock_provider "azapi" {}

variables {
  subscription_id       = "00000000-0000-0000-0000-000000000003"
  budget_email          = "alertas@genaipocs.example"
  observability_enabled = true
  log_alerts_enabled    = true
}

run "alerts_off_by_default_with_observability_on" {
  command = plan

  variables {
    log_alerts_enabled = false
  }

  assert {
    condition     = length(azurerm_monitor_scheduled_query_rules_alert_v2.llm_cost_runaway) == 0 && length(azurerm_monitor_scheduled_query_rules_alert_v2.llm_error_burn) == 0
    error_message = "Sin log_alerts_enabled no hay reglas de log: cobran por evaluación aunque no haya tráfico."
  }

  assert {
    condition     = length(azurerm_log_analytics_workspace.main) == 1 && length(azurerm_application_insights.main) == 1 && length(azurerm_monitor_action_group.oncall) == 1
    error_message = "Workspace, Application Insights y action group siguen con observability_enabled (no cuestan en reposo)."
  }
}

run "alerts_need_observability" {
  command = plan

  variables {
    observability_enabled = false
  }

  assert {
    condition     = length(azurerm_monitor_scheduled_query_rules_alert_v2.llm_cost_runaway) == 0
    error_message = "Las alertas leen Application Insights: sin observabilidad no se crean."
  }
}

run "alerts_every_15_minutes_by_default" {
  command = plan

  assert {
    condition     = azurerm_monitor_scheduled_query_rules_alert_v2.llm_cost_runaway[0].evaluation_frequency == "PT15M"
    error_message = "Por defecto, 15 min (0,46 €/mes por regla en lugar de 1,37 €)."
  }

  assert {
    condition     = azurerm_monitor_scheduled_query_rules_alert_v2.llm_error_burn[0].evaluation_frequency == "PT15M"
    error_message = "Las dos alertas comparten la frecuencia."
  }
}

run "frequency_cannot_exceed_the_cost_window" {
  command = plan

  variables {
    log_alert_evaluation_frequency = "PT1H"
  }

  expect_failures = [var.log_alert_evaluation_frequency]
}
