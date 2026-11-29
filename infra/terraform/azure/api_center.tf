# Pasada 6.P1, carril A en Azure: API Center como registro de servidores MCP.
# Equivalente de Agent Registry en GCP (6.G3) y de AWS Agent Registry (aws/mcp_gateway.tf): el
# catálogo gobernado de qué servidores hay, dónde están y qué tools ofrecen. Lo consumen el portal
# de API Center, el endpoint de registro MCP (`v0.1/servers`, el que configuran VS Code o GitHub
# Copilot) y el catálogo privado de tools de Foundry (preview).
#
# Desactivado por defecto (api_center_enabled = false). Coste: plan Free (0 $; límite de APIs y
# sin SLA); Standard va incluido si se enlaza con un APIM Standard o Premium. ARM no expone el
# SKU: el servicio nace en Free.
#
# azurerm no modela API Center: azapi con la última versión de la API (2024-06-01-preview). Su enum
# `ApiKind` no incluye todavía `mcp` (sí el portal); `modelAsString` admite el valor, pero hasta
# validarlo en la nube (pendientes-cloud.md) es el punto de riesgo de este fichero.

locals {
  api_center = var.api_center_enabled ? 1 : 0
  # Mismos servidores y URLs base que APIM (mcp_gateway.tf); el endpoint MCP es <base>/mcp.
  api_center_servers = var.api_center_enabled ? var.mcp_server_base_urls : {}
  # Tools de cada servidor desde los contratos versionados: una sola fuente de verdad.
  api_center_tools = {
    for server in keys(local.api_center_servers) : server => [
      for tool in jsondecode(file("${path.module}/../../../services/mcp_servers/contracts/${server}.json")).tools : tool.name
    ]
  }
  # Misma versión que el paquete mcp-servers (y que recordVersion en AWS Agent Registry).
  api_center_version = "0.1.0"
  api_center_environment = {
    dev  = "development"
    test = "testing"
    pre  = "staging"
    prod = "production"
  }
}

resource "azapi_resource" "api_center" {
  count     = local.api_center
  type      = "Microsoft.ApiCenter/services@2024-06-01-preview"
  name      = "apic-${local.caf_suffix}"
  parent_id = azurerm_resource_group.main.id
  location  = azurerm_resource_group.main.location
  tags      = local.tags

  body = {
    properties = {}
  }
}

# API Center solo admite un workspace, `default`.
resource "azapi_resource" "api_center_workspace" {
  count     = local.api_center
  type      = "Microsoft.ApiCenter/services/workspaces@2024-06-01-preview"
  name      = "default"
  parent_id = azapi_resource.api_center[0].id

  body = {
    properties = {
      title       = "Genaipocs"
      description = "Servidores MCP y APIs de Genaipocs."
    }
  }
}

# Dónde corren los servidores (Container Apps en la fase 14): un entorno por entorno de Terraform.
resource "azapi_resource" "api_center_environment" {
  count     = local.api_center
  type      = "Microsoft.ApiCenter/services/workspaces/environments@2024-06-01-preview"
  name      = var.environment
  parent_id = azapi_resource.api_center_workspace[0].id

  body = {
    properties = {
      title       = "Genaipocs ${var.environment}"
      description = "Container Apps de ${local.name} (fase 14)."
      kind        = lookup(local.api_center_environment, var.environment, "development")
    }
  }
}

resource "azapi_resource" "api_center_mcp" {
  for_each  = local.api_center_servers
  type      = "Microsoft.ApiCenter/services/workspaces/apis@2024-06-01-preview"
  name      = "genaipocs-${each.key}"
  parent_id = azapi_resource.api_center_workspace[0].id

  body = {
    properties = {
      title       = "Genaipocs ${each.key}"
      kind        = "mcp"
      summary     = "Servidor MCP ${each.key} de Genaipocs (OAuth 2.1, un audience por servidor)."
      description = "Tools: ${join(", ", local.api_center_tools[each.key])}. Contrato versionado en services/mcp_servers/contracts/${each.key}.json."
      externalDocumentation = [{
        title = "Fase 6 · Tools y MCP"
        url   = "https://github.com/SergioVelmay/GenAI_PoCs/blob/main/docs/fase-6-tools-mcp.md"
      }]
    }
  }
}

resource "azapi_resource" "api_center_mcp_version" {
  for_each  = azapi_resource.api_center_mcp
  type      = "Microsoft.ApiCenter/services/workspaces/apis/versions@2024-06-01-preview"
  name      = "v${replace(local.api_center_version, ".", "-")}"
  parent_id = each.value.id

  body = {
    properties = {
      title          = local.api_center_version
      lifecycleStage = var.environment == "prod" ? "production" : "development"
    }
  }
}

# Con el portal, API Center genera las definiciones del transporte; por ARM solo se declara.
resource "azapi_resource" "api_center_mcp_definition" {
  for_each  = azapi_resource.api_center_mcp_version
  type      = "Microsoft.ApiCenter/services/workspaces/apis/versions/definitions@2024-06-01-preview"
  name      = "streamable-http"
  parent_id = each.value.id

  body = {
    properties = {
      title       = "Streamable HTTP"
      description = "Transporte MCP Streamable HTTP en /mcp."
    }
  }
}

resource "azapi_resource" "api_center_mcp_deployment" {
  for_each  = azapi_resource.api_center_mcp
  type      = "Microsoft.ApiCenter/services/workspaces/apis/deployments@2024-06-01-preview"
  name      = var.environment
  parent_id = each.value.id

  body = {
    properties = {
      title         = "Genaipocs ${each.key} (${var.environment})"
      environmentId = "/workspaces/default/environments/${azapi_resource.api_center_environment[0].name}"
      definitionId  = "/workspaces/default/apis/${each.value.name}/versions/${azapi_resource.api_center_mcp_version[each.key].name}/definitions/${azapi_resource.api_center_mcp_definition[each.key].name}"
      state         = "active"
      server = {
        runtimeUri = ["${trimsuffix(local.api_center_servers[each.key], "/")}/mcp"]
      }
    }
  }
}

# Leer el inventario (portal, endpoint de registro MCP y catálogo privado de Foundry).
resource "azurerm_role_assignment" "me_api_center_reader" {
  count                = local.api_center
  scope                = azapi_resource.api_center[0].id
  role_definition_name = "Azure API Center Data Reader"
  principal_id         = data.azurerm_client_config.current.object_id
}
