# 14 B.8b: ticketing_api, los servidores MCP y su gateway en Container Apps, con OBO sin secreto.
# Desactivado por defecto (mcp_apps_enabled). Capa efímera, salvo la identidad del gateway.
#
#   cliente ──token del usuario──▶ gateway ──OBO: token por servidor──▶ MCP ──▶ ticketing_api ──▶ PostgreSQL
#           (ingress pública, IPs)         (ingress interna del entorno)          (private endpoint)
#
# - Entrada: solo el gateway es público. ticketing_api no autentica (es una API interna) y los
#   servidores MCP solo esperan al gateway: su ingress es interna y no son alcanzables desde fuera.
# - OBO sin secreto: el gateway se autentica en Entra con el token de una identidad gestionada
#   **asignada por el usuario** (Entra no admite la del sistema como credencial federada). La
#   credencial federada está en `azure-identity` (gateway_federated_principal_id).
#   La identidad es gratis y tiene su propio interruptor (mcp_gateway_identity_enabled): sobrevive
#   a las sesiones, y así no hay que rehacer la credencial federada en cada una.
# - Usuario → cliente: Entra solo da el `oid`. MCP__IDENTITY_LINKS viaja como secreto de Container
#   Apps en los tres servidores y en el gateway (con `oid` y sin vínculos no arrancan, 14 B.7).
# - Sin sesiones MCP en memoria (FASTMCP_STATELESS_HTTP) y una réplica como máximo: el consentimiento
#   del partner sí se guarda en memoria.
# - Mínimo privilegio: sin roles de Foundry ni de Cosmos (`models = false`). ticketing_api entra en
#   PostgreSQL con su rol (`scripts/grant_postgres_principal.py --profile ticketing`).

locals {
  mcp_on = local.container_apps_on && var.mcp_apps_enabled

  apps_domain = try(azurerm_container_app_environment.main[0].default_domain, "")
  # Nombre de cada aplicación y URL interna (certificado de la plataforma, sin salir del entorno).
  ticketing_app = "ca-tkt-${local.caf_suffix}"
  gateway_app   = "ca-mcpgw-${local.caf_suffix}"
  mcp_servers = {
    catalog   = { short = "mcpcat", port = 8101 }
    ticketing = { short = "mcptkt", port = 8102 }
    refunds   = { short = "mcpref", port = 8103 }
  }
  mcp_server_urls = { for name, server in local.mcp_servers :
    name => "https://ca-${server.short}-${local.caf_suffix}.internal.${local.apps_domain}"
  }

  entra_login = "https://login.microsoftonline.com/${data.azurerm_client_config.current.tenant_id}"
  # Tokens v1 de `azure-identity`: `aud` es el App ID URI, con el tenant (política de Entra, 14 B.7).
  mcp_env = {
    MCP__AUTH              = "jwt"
    MCP__ISSUER            = "https://sts.windows.net/${data.azurerm_client_config.current.tenant_id}/"
    MCP__JWKS_URI          = "${local.entra_login}/discovery/v2.0/keys"
    MCP__AUDIENCE_TEMPLATE = "api://${data.azurerm_client_config.current.tenant_id}/genaipocs-mcp/{server}"
    MCP__CUSTOMER_CLAIM    = "oid"
    # Sin sesiones MCP en memoria: tras escalar a cero o cambiar de revisión, la sesión de un
    # cliente daría 404. La réplica única sigue: el consentimiento del partner sí vive en memoria.
    FASTMCP_STATELESS_HTTP = "true"
  }
  mcp_secrets = {
    MCP__IDENTITY_LINKS = jsonencode({ (data.azurerm_client_config.current.object_id) = var.mcp_demo_customer_id })
  }

  internal_service = merge(local.public_service, {
    external     = false
    models       = false
    knowledge    = false
    min_replicas = var.mcp_min_replicas
    max_replicas = 1
  })

  mcp_apps = local.mcp_on ? merge(
    {
      ticketing_api = merge(local.internal_service, {
        short        = "tkt"
        image        = var.container_images.ticketing_api
        cpu          = 0.5
        args         = []
        max_replicas = var.container_apps_max_replicas # Sin estado: puede escalar.
        env = {
          POSTGRES__HOST     = try(azurerm_postgresql_flexible_server.vector_db[0].fqdn, "")
          POSTGRES__PORT     = "5432"
          POSTGRES__DATABASE = "genaipocs"
          POSTGRES__USER     = local.ticketing_app
          POSTGRES__AUTH     = "azure"
          POSTGRES__SSL      = "require"
        }
      })
      mcp_gateway = merge(local.internal_service, {
        short        = "mcpgw"
        image        = var.container_images.mcp_servers
        cpu          = 0.5
        args         = ["gateway"]
        port         = 8100
        external     = true
        identity_ids = azurerm_user_assigned_identity.mcp_gateway[*].id
        secrets      = local.mcp_secrets
        env = merge(local.mcp_env, {
          MCP__PUBLIC_URL_TEMPLATE = "https://${local.gateway_app}.${local.apps_domain}"
          MCP__SERVERS             = jsonencode({ for name, url in local.mcp_server_urls : name => "${url}/mcp" })
          MCP__EXCHANGER           = "entra"
          MCP__ENTRA__TENANT_ID    = data.azurerm_client_config.current.tenant_id
          MCP__ENTRA__CLIENT_ID    = var.mcp_gateway_client_id
          # La identidad que firma la aserción; sin secreto de cliente.
          MCP__ENTRA__MANAGED_IDENTITY_CLIENT_ID = try(azurerm_user_assigned_identity.mcp_gateway[0].client_id, "")
          # El token de entrada tiene su propia audiencia: exige ISSUER y JWKS explícitos (14 B.7).
          MCP__GATEWAY_AUTH__ISSUER   = local.mcp_env.MCP__ISSUER
          MCP__GATEWAY_AUTH__JWKS_URI = local.mcp_env.MCP__JWKS_URI
          MCP__GATEWAY_AUTH__AUDIENCE = "api://${data.azurerm_client_config.current.tenant_id}/genaipocs-mcp-gateway"
        })
      })
    },
    { for name, server in local.mcp_servers : "mcp_${name}" => merge(local.internal_service, {
      short   = server.short
      image   = var.container_images.mcp_servers
      cpu     = 0.5
      args    = [name]
      port    = server.port
      secrets = local.mcp_secrets
      env = merge(local.mcp_env, {
        MCP__PUBLIC_URL_TEMPLATE = local.mcp_server_urls[name]
        TICKETING_API__BASE_URL  = "https://${local.ticketing_app}.internal.${local.apps_domain}"
        # Más que en local (5 s). No evita el error del arranque en frío: antes corta el tiempo máximo
        # de cada tool (10 s; 15 s en el reembolso). Eso lo resuelve mcp_min_replicas = 1.
        TICKETING_API__TIMEOUT_S = "30"
      })
    }) },
  ) : {}
}

# Capa base, sin coste: la credencial federada de `azure-identity` apunta a su object ID.
resource "azurerm_user_assigned_identity" "mcp_gateway" {
  count               = var.mcp_gateway_identity_enabled ? 1 : 0
  name                = "id-mcpgw-${local.caf_suffix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

# Los requisitos se comprueban al planificar, antes de crear nada que cobre.
resource "terraform_data" "mcp_requirements" {
  count = var.mcp_apps_enabled ? 1 : 0

  lifecycle {
    precondition {
      condition     = var.container_apps_enabled && var.vector_db_enabled
      error_message = "mcp_apps_enabled exige container_apps_enabled y vector_db_enabled (PostgreSQL de ticketing_api)."
    }
    precondition {
      condition     = var.mcp_gateway_identity_enabled && var.mcp_gateway_client_id != ""
      error_message = "El OBO necesita mcp_gateway_identity_enabled y mcp_gateway_client_id (output gateway_client_id de azure-identity)."
    }
    precondition {
      condition     = var.mcp_demo_customer_id != ""
      error_message = "Con el claim oid hace falta mcp_demo_customer_id: el cliente de Genaipocs de quien despliega."
    }
  }
}
