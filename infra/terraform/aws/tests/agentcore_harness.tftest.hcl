# Pasada 7.P4: plan simulado (sin credenciales, sin red, sin coste) del AgentCore harness.
# `terraform validate` no evalúa los recursos con count = 0; este plan sí.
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

  mock_resource "aws_bedrockagentcore_harness" {
    defaults = {
      arn = "arn:aws:bedrock-agentcore:eu-north-1:000000000000:harness/genaipocs_dev_booking_harness-abc123"
    }
  }
}

variables {
  budget_email = "alertas@genaipocs.example"
}

run "harness_disabled_by_default" {
  command = plan

  assert {
    condition     = length(aws_bedrockagentcore_harness.booking) == 0 && output.agentcore_harness_arn == null
    error_message = "Sin agentcore_harness_enabled no se crea el harness."
  }
}

run "harness_is_built_from_the_agent_spec_contract" {
  command = plan

  variables {
    agentcore_harness_enabled = true
  }

  assert {
    condition     = aws_bedrockagentcore_harness.booking[0].harness_name == "genaipocs_dev_booking_harness"
    error_message = "Nombre con guiones bajos: el harness solo admite [a-zA-Z][a-zA-Z0-9_]{0,39}."
  }

  assert {
    condition     = length(aws_bedrockagentcore_harness.booking[0].tool) == 9 && alltrue([for t in aws_bedrockagentcore_harness.booking[0].tool : t.type == "inline_function"])
    error_message = "Las nueve tools del AgentSpec, todas inline functions (se ejecutan en el backend)."
  }

  assert {
    condition     = [for a in aws_bedrockagentcore_harness.booking[0].allowed_tools : a] == [for t in aws_bedrockagentcore_harness.booking[0].tool : "@${t.name}"]
    error_message = "allowedTools = solo nuestras tools: sin la lista, el modelo tendría shell y ficheros."
  }

  assert {
    condition     = length(aws_bedrockagentcore_harness.booking[0].memory[0].disabled) == 1 && aws_bedrockagentcore_harness.booking[0].max_iterations == 6
    error_message = "Memoria del harness desactivada (preferencias propias) y el límite del AgentSpec."
  }

  assert {
    condition     = aws_bedrockagentcore_harness.booking[0].model[0].bedrock_model_config[0].model_id == "eu.anthropic.claude-haiku-4-5-20251001-v1:0"
    error_message = "El modelo lo fija Terraform: el mismo que BEDROCK__CHAT_MODEL_ID."
  }
}

run "roles_follow_least_privilege" {
  command = plan

  variables {
    agentcore_harness_enabled = true
  }

  assert {
    condition     = !contains(flatten([for s in data.aws_iam_policy_document.agentcore_harness[0].statement : s.actions]), "sts:AssumeRole")
    error_message = "El rol del harness no puede cambiar de rol."
  }

  assert {
    condition     = contains(data.aws_iam_policy_document.agentcore_harness[0].statement[0].resources, "arn:aws:bedrock:eu-north-1:000000000000:inference-profile/eu.anthropic.claude-haiku-4-5-20251001-v1:0")
    error_message = "Inferencia solo con el perfil elegido."
  }

  assert {
    condition     = toset(data.aws_iam_policy_document.agentcore_harness_invoke[0].statement[0].actions) == toset(["bedrock-agentcore:InvokeHarness", "bedrock-agentcore:InvokeAgentRuntime"])
    error_message = "Invocar exige InvokeHarness e InvokeAgentRuntime; nunca InvokeAgentRuntimeCommand."
  }
}
