# Pasada 6.P1: plan simulado (sin credenciales, sin red, sin coste) de API Center como registro
# MCP. `terraform validate` no evalúa los recursos con count = 0; este plan sí, incluida la
# validación de esquema de azapi (el `kind = "mcp"` que el enum publicado aún no lista).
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

  # azapi exige un id de ARM válido como `parent_id`.
  mock_resource "azurerm_resource_group" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev"
    }
  }
}

mock_provider "azapi" {
  mock_resource "azapi_resource" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-genaipocs-dev/providers/Microsoft.ApiCenter/services/apic-genaipocs-dev-swc-001"
    }
  }
}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000003"
  budget_email    = "alertas@genaipocs.example"
  mcp_server_base_urls = {
    catalog   = "https://mcp.genaipocs.example/catalog"
    ticketing = "https://mcp.genaipocs.example/ticketing"
    refunds   = "https://mcp.genaipocs.example/refunds/"
  }
}

run "api_center_disabled_by_default" {
  command = plan

  assert {
    condition     = length(azapi_resource.api_center) == 0 && length(azapi_resource.api_center_mcp) == 0 && output.api_center_mcp_registry_url == null
    error_message = "Sin api_center_enabled no se crea nada (aunque haya URLs para APIM)."
  }
}

run "one_mcp_server_per_url_with_tools_from_the_contract" {
  command = plan

  variables {
    api_center_enabled = true
  }

  assert {
    condition     = azapi_resource.api_center[0].name == "apic-genaipocs-dev-swc-001"
    error_message = "Nombre CAF: apic-<carga>-<entorno>-<región>-<instancia>."
  }

  assert {
    condition     = toset(keys(azapi_resource.api_center_mcp)) == toset(["catalog", "ticketing", "refunds"])
    error_message = "Un servidor MCP registrado por cada URL."
  }

  assert {
    condition     = alltrue([for api in azapi_resource.api_center_mcp : api.body.properties.kind == "mcp"])
    error_message = "Los servidores se registran con kind = mcp (no rest)."
  }

  assert {
    condition     = strcontains(azapi_resource.api_center_mcp["refunds"].body.properties.description, "Tools: request_refund.")
    error_message = "La lista de tools sale del contrato versionado."
  }

  assert {
    condition     = azapi_resource.api_center_mcp_deployment["refunds"].body.properties.server.runtimeUri == ["https://mcp.genaipocs.example/refunds/mcp"]
    error_message = "El despliegue apunta al endpoint /mcp (sin doble barra)."
  }

  assert {
    condition     = azapi_resource.api_center_environment[0].body.properties.kind == "development" && azapi_resource.api_center_mcp_version["catalog"].body.properties.lifecycleStage == "development"
    error_message = "El entorno dev se registra como development."
  }

  assert {
    condition     = output.api_center_mcp_registry_url == "https://apic-genaipocs-dev-swc-001.data.swedencentral.azure-apicenter.ms/workspaces/default/v0.1/servers"
    error_message = "El endpoint de registro MCP sigue el formato documentado."
  }

  assert {
    condition     = azurerm_role_assignment.me_api_center_reader[0].role_definition_name == "Azure API Center Data Reader"
    error_message = "Quien despliega puede leer el inventario."
  }
}
