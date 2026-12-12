# 14 A.7: plan simulado (sin credenciales, sin red, sin coste) de las colas del flujo asíncrono del
# orquestador en Service Bus, sin los workers de Container Apps.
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

  # Ids con la forma que valida el proveedor (plan de servicio, identidad, ámbitos de los roles).
  mock_resource "azurerm_resource_group" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev"
    }
  }

  mock_resource "azurerm_servicebus_namespace" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.ServiceBus/namespaces/sb-genaipocs-dev-swc-001"
    }
  }

  mock_resource "azurerm_servicebus_queue" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.ServiceBus/namespaces/sb-genaipocs-dev-swc-001/queues/case.outcomes"
    }
  }

  mock_resource "azurerm_user_assigned_identity" {
    override_during = plan
    defaults = {
      id           = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-rev-genaipocs-dev-swc-001"
      principal_id = "00000000-0000-0000-0000-000000000004"
      client_id    = "00000000-0000-0000-0000-000000000005"
    }
  }

  mock_resource "azurerm_storage_account" {
    override_during = plan
    defaults = {
      id                    = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.Storage/storageAccounts/stfngenaipocsdevswc001"
      primary_blob_endpoint = "https://stfngenaipocsdevswc001.blob.core.windows.net/"
    }
  }

  mock_resource "azurerm_service_plan" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.Web/serverFarms/asp-rev-genaipocs-dev-swc-001"
    }
  }

  mock_resource "azurerm_application_insights" {
    override_during = plan
    defaults = {
      id                = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.Insights/components/appi-genaipocs-dev-swc-001"
      connection_string = "InstrumentationKey=00000000-0000-0000-0000-000000000006"
    }
  }
}

mock_provider "azapi" {}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000003"
  budget_email    = "alertas@genaipocs.example"
}

run "orchestrator_queues_disabled_by_default" {
  command = plan

  assert {
    condition = (
      length(azurerm_servicebus_queue.case_triaged) == 0
      && length(azurerm_servicebus_queue.support_emails) == 0
      && length(azurerm_servicebus_queue.case_review) == 0
    )
    error_message = "Sin orchestrator_queues_enabled ni workers no hay colas del orquestador."
  }
}

run "orchestrator_queues_cover_the_whole_async_flow_without_workers" {
  command = plan

  variables {
    orchestrator_queues_enabled = true
  }

  assert {
    condition = (
      sort(concat(
        [for queue in azurerm_servicebus_queue.case_triaged : queue.name],
        [for queue in azurerm_servicebus_queue.support_emails : queue.name],
        [for queue in azurerm_servicebus_queue.case_review : queue.name],
      ))
      == tolist([
        "case.outcomes", "case.triaged.creative", "case.triaged.knowledge",
        "case.triaged.refunds", "support.emails",
      ])
    )
    error_message = "El triaje publica en case.triaged.* y Service Bus no crea colas al publicar: tienen que existir todas."
  }

  assert {
    condition     = length(azurerm_container_app.triage_worker) == 0 && length(azurerm_function_app_flex_consumption.review) == 0
    error_message = "Las colas solas no crean workers ni la Function App de revisión."
  }
}

run "orchestrator_queues_with_case_review_keep_one_outcomes_queue" {
  command = plan

  variables {
    orchestrator_queues_enabled = true
    case_review_enabled         = true
  }

  assert {
    condition = (
      sort([for queue in azurerm_servicebus_queue.case_review : queue.name])
      == tolist(["case.outcomes", "case.review_requests", "case.reviews"])
    )
    error_message = "case.outcomes es la misma cola (misma dirección) con y sin la revisión: activar una no recrea la otra."
  }
}
