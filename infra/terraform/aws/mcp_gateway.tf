# Fase 6.4, carril A en AWS: AgentCore Gateway como MCP Gateway delante de los tres servidores.
# Desactivado por defecto (mcp_gateway_enabled = false). Coste en reposo ~0 $: se paga por
# llamada. Requiere los servidores MCP publicados por HTTPS (fase 13) y un IdP OIDC (Cognito).

locals {
  mcp_gateway = var.mcp_gateway_enabled ? 1 : 0
  mcp_scopes = {
    catalog   = ["catalog:read"]
    ticketing = ["orders:read"]
    refunds   = ["refunds:write"]
  }
}

data "aws_iam_policy_document" "mcp_gateway_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["bedrock-agentcore.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_iam_role" "mcp_gateway" {
  count              = local.mcp_gateway
  name               = "${local.name}-mcp-gateway"
  assume_role_policy = data.aws_iam_policy_document.mcp_gateway_trust.json
}

# Lo mínimo para el token exchange: token de workload, token OAuth del vault y su secreto.
data "aws_iam_policy_document" "mcp_gateway" {
  statement {
    sid = "TokenExchange"
    actions = [
      "bedrock-agentcore:GetWorkloadAccessToken",
      "bedrock-agentcore:GetResourceOauth2Token",
    ]
    resources = ["*"]
  }
  statement {
    sid       = "OAuthClientSecret"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = ["arn:aws:secretsmanager:${var.region}:${data.aws_caller_identity.current.account_id}:secret:bedrock-agentcore*"]
  }
}

# 6.P2: sin estos tres permisos, el gateway con policy engine deniega todo (InternalServerException
# al listar tools), aunque haya `permit`. Ambos recursos: el engine y el propio gateway.
data "aws_iam_policy_document" "mcp_gateway_policy" {
  statement {
    sid       = "PolicyEngine"
    actions   = ["bedrock-agentcore:GetPolicyEngine"]
    resources = ["arn:aws:bedrock-agentcore:${var.region}:${data.aws_caller_identity.current.account_id}:policy-engine/*"]
  }
  statement {
    sid = "AuthorizeToolCalls"
    actions = [
      "bedrock-agentcore:AuthorizeAction",
      "bedrock-agentcore:PartiallyAuthorizeActions",
    ]
    resources = [
      "arn:aws:bedrock-agentcore:${var.region}:${data.aws_caller_identity.current.account_id}:policy-engine/*",
      "arn:aws:bedrock-agentcore:${var.region}:${data.aws_caller_identity.current.account_id}:gateway/*",
    ]
  }
}

resource "aws_iam_role_policy" "mcp_gateway_policy" {
  count  = local.mcp_gateway
  role   = aws_iam_role.mcp_gateway[0].id
  policy = data.aws_iam_policy_document.mcp_gateway_policy.json
}

resource "aws_iam_role_policy" "mcp_gateway" {
  count  = local.mcp_gateway
  role   = aws_iam_role.mcp_gateway[0].id
  policy = data.aws_iam_policy_document.mcp_gateway.json
}

# Cliente OAuth del gateway en el IdP. On-Behalf-Of (RFC 8693): cambia el token del usuario por
# uno con el audience y el scope de cada servidor. Sin passthrough del token de entrada.
resource "aws_bedrockagentcore_oauth2_credential_provider" "mcp" {
  count                      = local.mcp_gateway
  name                       = "${local.name}-mcp-obo"
  credential_provider_vendor = "CustomOauth2"

  oauth2_provider_config {
    custom_oauth2_provider_config {
      client_id_wo                  = var.mcp_oauth_client_id
      client_secret_wo              = var.mcp_oauth_client_secret
      client_credentials_wo_version = var.mcp_oauth_credentials_version

      oauth_discovery {
        discovery_url = var.mcp_oidc_discovery_url
      }

      on_behalf_of_token_exchange_config {
        grant_type = "TOKEN_EXCHANGE"
        token_exchange_grant_type_config {
          actor_token_content = "NONE"
        }
      }
    }
  }
}

resource "aws_bedrockagentcore_gateway" "mcp" {
  count           = local.mcp_gateway
  name            = "${local.name}-mcp"
  description     = "MCP Gateway de Genaipocs: catalog, ticketing y refunds"
  role_arn        = aws_iam_role.mcp_gateway[0].arn
  protocol_type   = "MCP"
  authorizer_type = "CUSTOM_JWT"

  authorizer_configuration {
    custom_jwt_authorizer {
      discovery_url    = var.mcp_oidc_discovery_url
      allowed_audience = [var.mcp_gateway_audience]
      allowed_scopes   = sort(distinct(flatten(values(local.mcp_scopes))))
    }
  }

  protocol_configuration {
    mcp {
      instructions       = "Catálogo, pedidos y reembolsos del cliente autenticado de Genaipocs."
      supported_versions = ["2025-06-18", "2025-11-25"]
    }
  }

  # 6.P2: cada tools/call pasa por AgentCore Policy. LOG_ONLY registra la decisión sin aplicarla
  # (para ver qué se denegaría con tráfico real); ENFORCE deniega.
  policy_engine_configuration {
    arn  = aws_bedrockagentcore_policy_engine.mcp[0].policy_engine_arn
    mode = var.mcp_policy_mode
  }

  depends_on = [aws_iam_role_policy.mcp_gateway_policy]
}

# ---------- Pasada 6.P2: AgentCore Policy (Cedar) ----------
# Un `permit` por tool, generado desde services/mcp_servers/contracts/policies.json por
# `python -m genaipocs_mcp.policies --update` (la misma fuente que APIM, Apigee y el gateway propio).
# Deny por defecto: lo que no tiene `permit` no pasa. Coste: por autorización, ~0 en reposo.

locals {
  # Solo las tools de los servidores que son targets del gateway (sin target, la acción no existe).
  mcp_policies = var.mcp_gateway_enabled ? {
    for name, statement in jsondecode(file("${path.module}/generated/mcp_policies.json")) :
    name => statement if contains(
      concat(keys(var.mcp_server_urls), var.partner_enabled ? ["partner"] : []),
      split("_", name)[0],
    )
  } : {}
}

resource "aws_bedrockagentcore_policy_engine" "mcp" {
  count       = local.mcp_gateway
  name        = replace("${local.name}_mcp", "-", "_")
  description = "Política por tool y por argumento del MCP Gateway de Genaipocs."
}

resource "aws_bedrockagentcore_policy" "mcp" {
  for_each         = local.mcp_policies
  name             = each.key
  policy_engine_id = aws_bedrockagentcore_policy_engine.mcp[0].policy_engine_id
  description      = "Generada desde contracts/policies.json"
  # Rechaza la política si el validador de Cedar encuentra errores contra el esquema de las tools.
  validation_mode = "FAIL_ON_ANY_FINDINGS"

  definition {
    cedar {
      statement = replace(each.value, "{gateway_arn}", aws_bedrockagentcore_gateway.mcp[0].gateway_arn)
    }
  }

  # El esquema de Cedar se genera con las tools de los targets: primero tienen que existir.
  depends_on = [aws_bedrockagentcore_gateway_target.mcp, aws_bedrockagentcore_gateway_target.partner]
}

resource "aws_bedrockagentcore_gateway_target" "mcp" {
  for_each = var.mcp_gateway_enabled ? var.mcp_server_urls : {}

  name               = each.key
  gateway_identifier = aws_bedrockagentcore_gateway.mcp[0].gateway_id
  description        = "Servidor MCP ${each.key} (FastMCP en ECS, fase 13)"

  credential_provider_configuration {
    oauth {
      provider_arn = aws_bedrockagentcore_oauth2_credential_provider.mcp[0].credential_provider_arn
      scopes       = local.mcp_scopes[each.key]
      grant_type   = "TOKEN_EXCHANGE"
    }
  }

  target_configuration {
    mcp {
      mcp_server {
        endpoint = each.value
        # DYNAMIC: tools descubiertas en cada llamada con el token del usuario (OBO sin 2LO).
        listing_mode = "DYNAMIC"
      }
    }
  }
}

# ---------- Pasada 6.P1: AWS Agent Registry (catálogo de servidores MCP) ----------
# Equivalente de Agent Registry en GCP (6.G3) y de API Center en Azure (api_center.tf). GA desde el
# 31-08-2026 con su propio espacio de nombres (`agent-registry`; el de la preview,
# `bedrock-agentcore`, dejó de admitirse el 30-10-2026): por eso aws_agentregistry_registry y no
# aws_bedrockagentcore_registry. Terraform crea el registro; los registros de cada servidor los
# genera `python -m genaipocs_mcp.registry` desde los contratos (el provider no los modela).
# Coste: gratis hasta 5000 registros y 1 M de búsquedas al mes.
# Sin auto_detection_configuration: solo admite el ámbito ORGANIZATION (AWS Organizations) y
# descubre lo que corre en AgentCore Runtime o Gateway, no nuestros servidores en ECS.

resource "aws_agentregistry_registry" "mcp" {
  count       = var.agent_registry_enabled ? 1 : 0
  name        = "${local.name}-mcp"
  description = "Servidores MCP de Genaipocs (catalog, ticketing, refunds) y sus tools."

  # Quién puede buscar en el registro (API de descubrimiento y endpoint MCP del registro): IAM
  # (`agent-registry:SearchDiscoverableRegistryRecords`). CUSTOM_JWT abriría la búsqueda a
  # clientes fuera de AWS con el mismo IdP que el gateway; no hace falta para nuestros agentes.
  discovery_configuration {
    authorizer_type = "AWS_IAM"
  }

  # Sin el bloque, cada registro espera a un curador (UpdateRegistryRecordStatus → APPROVED).
  dynamic "approval_configuration" {
    for_each = var.agent_registry_auto_approve ? [1] : []
    content {
      auto_approval_rules = ["APPROVE_ALL"]
    }
  }
}
