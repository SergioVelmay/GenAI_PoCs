# Pasada 9.P3: plan simulado (sin credenciales, sin red, sin coste) de la espera humana con SLA en
# Durable Functions (Flex Consumption). `terraform validate` no evalúa los recursos con count = 0.
# Las listas literales se comparan con tolist(): `sort(...) == [..]` compara lista con tupla y da false.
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

run "disabled_by_default" {
  command = plan

  assert {
    condition = (
      length(azurerm_servicebus_queue.case_review) == 0
      && length(azurerm_function_app_flex_consumption.review) == 0
      && output.case_review == null
    )
    error_message = "Sin case_review_enabled no hay colas, app ni output."
  }
}

run "queues_use_the_domain_topic_names" {
  command = plan

  variables {
    case_review_enabled = true
  }

  assert {
    condition = (
      sort([for queue in azurerm_servicebus_queue.case_review : queue.name])
      == tolist(["case.outcomes", "case.review_requests", "case.reviews"])
    )
    error_message = "Las colas se llaman como los temas del dominio (el adaptador de Service Bus no los traduce)."
  }

  assert {
    condition     = azurerm_servicebus_queue.case_review["review_requests"].default_message_ttl == "P14D"
    error_message = "Un aviso a operaciones vive 14 días, el máximo de Service Bus Basic (con P30D, 400 en el apply; 14 A.7)."
  }
}

run "flex_consumption_app_without_keys" {
  command = plan

  variables {
    case_review_enabled = true
    review_sla_seconds  = 120
  }

  assert {
    condition = (
      azurerm_service_plan.review[0].sku_name == "FC1"
      && azurerm_function_app_flex_consumption.review[0].runtime_name == "python"
      && azurerm_function_app_flex_consumption.review[0].runtime_version == "3.12"
      && azurerm_function_app_flex_consumption.review[0].maximum_instance_count == 10
    )
    error_message = "Flex Consumption (FC1), Python 3.12 (como la 9.P2) y techo de instancias."
  }

  assert {
    condition = (
      azurerm_storage_account.review[0].shared_access_key_enabled == false
      && azurerm_function_app_flex_consumption.review[0].storage_authentication_type == "UserAssignedIdentity"
      && azurerm_function_app_flex_consumption.review[0].webdeploy_publish_basic_authentication_enabled == false
      && azurerm_function_app_flex_consumption.review[0].https_only
    )
    error_message = "Sin claves de cuenta ni credenciales básicas de despliegue: todo con la identidad."
  }

  assert {
    condition = (
      azurerm_function_app_flex_consumption.review[0].app_settings["AzureWebJobsStorage__credential"] == "managedidentity"
      && azurerm_function_app_flex_consumption.review[0].app_settings["AzureWebJobsStorage__clientId"] == "00000000-0000-0000-0000-000000000005"
      && azurerm_function_app_flex_consumption.review[0].app_settings["SERVICEBUS__fullyQualifiedNamespace"] == "sb-genaipocs-dev-swc-001.servicebus.windows.net"
      && azurerm_function_app_flex_consumption.review[0].app_settings["SERVICEBUS__credential"] == "managedidentity"
      # Vacío a propósito (14 A.7): azurerm 4.81 escribe aquí una cadena con clave y el host no arranca.
      && azurerm_function_app_flex_consumption.review[0].app_settings["AzureWebJobsStorage"] == ""
    )
    error_message = "Conexiones por identidad (prefijos AzureWebJobsStorage y SERVICEBUS de function_app.py), sin connection strings."
  }

  assert {
    condition = (
      azurerm_function_app_flex_consumption.review[0].app_settings["REVIEW_SLA_SECONDS"] == "120"
      && azurerm_function_app_flex_consumption.review[0].app_settings["DURABLE_TASK_HUB"] == "CaseReview"
    )
    error_message = "El plazo y el task hub (host.json) llegan a la app."
  }

  assert {
    condition     = length(azurerm_function_app_flex_consumption.review[0].name) <= 32
    error_message = "Nombre de la Function App <= 32 caracteres."
  }

  assert {
    condition = alltrue([
      azurerm_function_app_flex_consumption.review[0].tags.layer == "ephemeral",
      azurerm_service_plan.review[0].tags.layer == "ephemeral",
      azurerm_storage_account.review[0].tags.layer == "ephemeral",
      azurerm_user_assigned_identity.review[0].tags.layer == "ephemeral",
    ])
    error_message = "Capa efímera (14 B.6): el sondeo de Durable cuesta ~1 € al mes sin casos."
  }
}

run "least_privilege" {
  command = plan

  variables {
    case_review_enabled = true
  }

  assert {
    condition = (
      sort([for role in azurerm_role_assignment.review_storage : role.role_definition_name])
      == tolist(["Storage Blob Data Owner", "Storage Queue Data Contributor", "Storage Table Data Contributor"])
      && alltrue([for role in azurerm_role_assignment.review_storage : role.scope == azurerm_storage_account.review[0].id])
    )
    error_message = "Los tres roles de datos del host y de Durable, solo sobre la cuenta de la app."
  }

  assert {
    condition = (
      azurerm_role_assignment.review_receives_outcomes[0].role_definition_name == "Azure Service Bus Data Receiver"
      && azurerm_role_assignment.review_receives_outcomes[0].scope == azurerm_servicebus_queue.case_review["outcomes"].id
      && alltrue([for role in azurerm_role_assignment.review_sends : role.role_definition_name == "Azure Service Bus Data Sender"])
      && sort(keys(azurerm_role_assignment.review_sends)) == tolist(["review_requests", "reviews"])
    )
    error_message = "Recibe solo de case.outcomes y envía solo a sus dos colas, sin Data Owner."
  }

  assert {
    condition     = length(azurerm_role_assignment.review_appi_publisher) == 0
    error_message = "Sin observabilidad no hay rol sobre Application Insights."
  }
}

run "telemetry_with_entra_id_when_observability_is_on" {
  command = plan

  variables {
    case_review_enabled   = true
    observability_enabled = true
  }

  assert {
    condition = (
      azurerm_function_app_flex_consumption.review[0].app_settings["APPLICATIONINSIGHTS_AUTHENTICATION_STRING"]
      == "ClientId=00000000-0000-0000-0000-000000000005;Authorization=AAD"
      && azurerm_role_assignment.review_appi_publisher[0].role_definition_name == "Monitoring Metrics Publisher"
    )
    error_message = "Application Insights sin claves: autenticación con la identidad y rol de publicación."
  }
}

run "sla_out_of_range_is_rejected" {
  command = plan

  variables {
    case_review_enabled = true
    review_sla_seconds  = 30
  }

  expect_failures = [var.review_sla_seconds]
}

run "decide_with_entra_instead_of_the_function_key" {
  command = plan

  variables {
    case_review_enabled         = true
    case_review_entra_client_id = "00000000-0000-0000-0000-0000000000c7"
  }

  assert {
    condition = (
      azurerm_function_app_flex_consumption.review[0].app_settings["REVIEW_DECIDE_AUTH"] == "entra"
      && azurerm_function_app_flex_consumption.review[0].auth_settings_v2[0].auth_enabled
      && azurerm_function_app_flex_consumption.review[0].auth_settings_v2[0].require_authentication
      && azurerm_function_app_flex_consumption.review[0].auth_settings_v2[0].unauthenticated_action == "Return401"
    )
    error_message = "Con Entra, la app pasa a anónima solo con la autenticación de App Service exigida delante."
  }

  assert {
    condition = (
      azurerm_function_app_flex_consumption.review[0].auth_settings_v2[0].active_directory_v2[0].client_id == "00000000-0000-0000-0000-0000000000c7"
      && azurerm_function_app_flex_consumption.review[0].auth_settings_v2[0].active_directory_v2[0].allowed_audiences == tolist(["api://00000000-0000-0000-0000-000000000001/genaipocs-case-review"])
      && startswith(azurerm_function_app_flex_consumption.review[0].auth_settings_v2[0].active_directory_v2[0].tenant_auth_endpoint, "https://sts.windows.net/")
    )
    error_message = "Tokens v1 de genaipocs-case-review: emisor sts.windows.net y aud = App ID URI."
  }
}

run "without_entra_the_function_key_stays" {
  command = plan

  variables {
    case_review_enabled = true
  }

  assert {
    condition = (
      azurerm_function_app_flex_consumption.review[0].app_settings["REVIEW_DECIDE_AUTH"] == "key"
      && length(azurerm_function_app_flex_consumption.review[0].auth_settings_v2) == 0
    )
    error_message = "Sin client ID, la clave de función como en la 14 A (nunca anónima sin autenticación delante)."
  }
}

run "entra_client_id_must_be_a_guid" {
  command = plan

  variables {
    case_review_entra_client_id = "genaipocs-case-review"
  }

  expect_failures = [var.case_review_entra_client_id]
}
