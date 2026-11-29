# Pasada 6.P1: plan simulado (sin credenciales, sin red, sin coste) de AWS Agent Registry.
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
}

variables {
  budget_email = "alertas@genaipocs.example"
}

run "registry_disabled_by_default" {
  command = plan

  assert {
    condition     = length(aws_agentregistry_registry.mcp) == 0 && output.agent_registry_id == null
    error_message = "Sin agent_registry_enabled no se crea el registro."
  }
}

run "registry_waits_for_a_curator_by_default" {
  command = plan

  variables {
    agent_registry_enabled = true
  }

  assert {
    condition     = aws_agentregistry_registry.mcp[0].name == "genaipocs-dev-mcp"
    error_message = "El registro sigue la convención <project>-<environment>-<pieza>."
  }

  assert {
    condition     = length(aws_agentregistry_registry.mcp[0].approval_configuration) == 0
    error_message = "Sin auto_approve, cada registro lo aprueba una persona."
  }
}

run "auto_approve_only_when_asked" {
  command = plan

  variables {
    agent_registry_enabled      = true
    agent_registry_auto_approve = true
  }

  assert {
    condition     = aws_agentregistry_registry.mcp[0].approval_configuration[0].auto_approval_rules == toset(["APPROVE_ALL"])
    error_message = "auto_approve se traduce en la regla APPROVE_ALL."
  }
}
