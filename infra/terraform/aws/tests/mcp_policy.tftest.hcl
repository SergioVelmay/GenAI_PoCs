# Pasada 6.P2: plan simulado de AgentCore Policy en el MCP Gateway (sin credenciales ni coste).
# El apply real (engine y gateway) se prueba en tests-emulator; aquí, la selección de políticas y
# la sustitución del ARN, que el emulador no valida.
#
#   terraform test   (en infra/terraform/aws; lo ejecuta la CI)

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "000000000000"
      arn        = "arn:aws:iam::000000000000:user/genaipocs-test"
    }
  }

  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}"
    }
  }

  mock_resource "aws_iam_role" {
    defaults = {
      arn = "arn:aws:iam::000000000000:role/genaipocs-dev-mcp-gateway"
    }
  }

  mock_resource "aws_bedrockagentcore_gateway" {
    defaults = {
      gateway_arn = "arn:aws:bedrock-agentcore:eu-north-1:000000000000:gateway/genaipocs-dev-mcp-abc123"
      gateway_id  = "genaipocs-dev-mcp-abc123"
    }
  }

  # `apply` simulado: los atributos que el provider valida como ARN necesitan uno realista.
  mock_resource "aws_s3vectors_index" {
    defaults = {
      index_arn = "arn:aws:s3vectors:eu-north-1:000000000000:bucket/genaipocs-dev-kb/index/kb"
    }
  }

  mock_resource "aws_s3_bucket" {
    defaults = {
      arn = "arn:aws:s3:::genaipocs-dev-docs"
    }
  }

  mock_resource "aws_bedrockagentcore_oauth2_credential_provider" {
    defaults = {
      credential_provider_arn = "arn:aws:bedrock-agentcore:eu-north-1:000000000000:token-vault/default/oauth2credentialprovider/genaipocs-dev-mcp-obo"
    }
  }

  mock_resource "aws_bedrockagentcore_policy_engine" {
    defaults = {
      policy_engine_arn = "arn:aws:bedrock-agentcore:eu-north-1:000000000000:policy-engine/genaipocs_dev_mcp-abc123defg"
      policy_engine_id  = "genaipocs_dev_mcp-abc123defg"
    }
  }
}

variables {
  budget_email            = "alertas@genaipocs.example"
  mcp_gateway_enabled     = true
  mcp_oidc_discovery_url  = "https://cognito-idp.eu-north-1.amazonaws.com/eu-north-1_EXAMPLE/.well-known/openid-configuration"
  mcp_oauth_client_id     = "genaipocs-gateway"
  mcp_oauth_client_secret = "solo-para-el-plan-simulado"
  mcp_server_urls = {
    catalog = "https://mcp.genaipocs.example/catalog/mcp"
    refunds = "https://mcp.genaipocs.example/refunds/mcp"
  }
}

run "one_permit_per_tool_of_the_gateway_targets" {
  command = apply

  assert {
    condition     = toset(keys(aws_bedrockagentcore_policy.mcp)) == toset(["catalog_get_event", "catalog_list_sessions", "catalog_search_events", "refunds_request_refund"])
    error_message = "Solo las tools de los servidores que son targets (sin ticketing)."
  }

  assert {
    condition     = strcontains(aws_bedrockagentcore_policy.mcp["refunds_request_refund"].definition[0].cedar[0].statement, "resource == AgentCore::Gateway::\"arn:aws:bedrock-agentcore:eu-north-1:000000000000:gateway/genaipocs-dev-mcp-abc123\"")
    error_message = "El marcador {gateway_arn} se sustituye por el ARN real del gateway."
  }

  assert {
    condition     = alltrue([for p in aws_bedrockagentcore_policy.mcp : !strcontains(p.definition[0].cedar[0].statement, "{gateway_arn}") && p.validation_mode == "FAIL_ON_ANY_FINDINGS"])
    error_message = "Ninguna política conserva el marcador y todas fallan ante errores de Cedar."
  }

  assert {
    condition     = aws_bedrockagentcore_gateway.mcp[0].policy_engine_configuration[0].mode == "LOG_ONLY"
    error_message = "Por defecto, LOG_ONLY: se observa antes de aplicar."
  }

  assert {
    condition     = aws_bedrockagentcore_policy_engine.mcp[0].name == "genaipocs_dev_mcp"
    error_message = "El nombre del engine solo admite [A-Za-z0-9_]."
  }
}

run "enforce_only_when_asked" {
  command = plan

  variables {
    mcp_policy_mode = "ENFORCE"
  }

  assert {
    condition     = aws_bedrockagentcore_gateway.mcp[0].policy_engine_configuration[0].mode == "ENFORCE"
    error_message = "ENFORCE se pide de forma explícita."
  }
}

run "invalid_mode_is_rejected" {
  command = plan

  variables {
    mcp_policy_mode = "AUDIT"
  }

  expect_failures = [var.mcp_policy_mode]
}

# 6.P3: la API del partner entra como target OpenAPI con 3LO y su permit sin scope.
run "partner_target_with_three_legged_oauth" {
  command = apply

  variables {
    partner_enabled       = true
    partner_api_url       = "https://partner.genaipocs.example"
    partner_client_id     = "genaipocs"
    partner_client_secret = "solo-para-el-plan-simulado"
  }

  assert {
    condition     = aws_bedrockagentcore_gateway_target.partner[0].credential_provider_configuration[0].oauth[0].grant_type == "AUTHORIZATION_CODE"
    error_message = "3LO: authorization code (el token es del cliente), no client credentials."
  }

  assert {
    condition     = jsondecode(aws_bedrockagentcore_gateway_target.partner[0].target_configuration[0].mcp[0].open_api_schema[0].inline_payload[0].payload).servers[0].url == "https://partner.genaipocs.example"
    error_message = "La OpenAPI del partner apunta a la URL real, no al simulador local."
  }

  assert {
    condition     = contains(keys(aws_bedrockagentcore_policy.mcp), "partner_get_partner_points") && !strcontains(aws_bedrockagentcore_policy.mcp["partner_get_partner_points"].definition[0].cedar[0].statement, "when")
    error_message = "El partner tiene su permit (sin scope: lo protege el consentimiento)."
  }
}
