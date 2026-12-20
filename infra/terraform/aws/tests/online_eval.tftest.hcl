# Pasada 12.P5: plan simulado (sin credenciales, sin red, sin coste) de la evaluación online de
# AgentCore. `terraform validate` no evalúa los recursos con count = 0; este plan sí. Los
# evaluadores y el muestreo salen de generated/online_eval.json (la especificación común).
# El id del Runtime se conoce tras el apply: `override_during = plan` lo fija en el plan.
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
    override_during = plan
    defaults = {
      arn = "arn:aws:iam::000000000000:role/genaipocs-dev-online-eval"
    }
  }

  mock_resource "aws_cloudwatch_log_group" {
    override_during = plan
    defaults = {
      arn = "arn:aws:logs:eu-north-1:000000000000:log-group:/genaipocs/dev/agent-eval"
    }
  }

  mock_resource "aws_bedrockagentcore_agent_runtime" {
    override_during = plan
    defaults = {
      agent_runtime_id  = "genaipocs_dev_booking-test"
      agent_runtime_arn = "arn:aws:bedrock-agentcore:eu-north-1:000000000000:runtime/genaipocs_dev_booking-test"
    }
  }
}

variables {
  budget_email            = "alertas@genaipocs.example"
  agentcore_enabled       = true
  agentcore_container_uri = "000000000000.dkr.ecr.eu-north-1.amazonaws.com/genaipocs-booking:test"
}

run "online_eval_disabled_by_default" {
  command = plan

  assert {
    condition     = length(aws_bedrockagentcore_online_evaluation_config.booking) == 0 && length(aws_cloudwatch_log_group.agent_eval) == 0 && output.online_eval == null
    error_message = "Sin online_eval_enabled no hay configuración, rol ni coste."
  }
}

run "no_runtime_means_nothing_to_evaluate" {
  command = plan

  variables {
    online_eval_enabled     = true
    agentcore_container_uri = ""
  }

  assert {
    condition     = length(aws_bedrockagentcore_online_evaluation_config.booking) == 0
    error_message = "Sin el agente en AgentCore Runtime no hay trazas que evaluar."
  }
}

run "config_follows_the_common_spec" {
  command = plan

  variables {
    online_eval_enabled = true
  }

  assert {
    condition = (
      aws_bedrockagentcore_online_evaluation_config.booking[0].online_evaluation_config_name == "booking_agent_online"
      && aws_bedrockagentcore_online_evaluation_config.booking[0].rule[0].sampling_config[0].sampling_percentage == 10
      && aws_bedrockagentcore_online_evaluation_config.booking[0].rule[0].session_config[0].session_timeout_minutes == 15
    )
    error_message = "Nombre (sin guiones), muestreo y sesión salen de la especificación común."
  }

  assert {
    condition = (
      toset([for e in aws_bedrockagentcore_online_evaluation_config.booking[0].evaluator : e.evaluator_id])
      == toset(["Builtin.Helpfulness", "Builtin.Faithfulness", "Builtin.ToolSelectionAccuracy", "Builtin.Harmfulness"])
    )
    error_message = "Un evaluador predefinido por criterio de la especificación."
  }

  assert {
    condition = (
      aws_bedrockagentcore_online_evaluation_config.booking[0].data_source_config[0].cloudwatch_logs[0].service_names == tolist(["genaipocs_dev_booking.DEFAULT"])
      && contains(aws_bedrockagentcore_online_evaluation_config.booking[0].data_source_config[0].cloudwatch_logs[0].log_group_names, "/aws/bedrock-agentcore/runtimes/genaipocs_dev_booking-test-DEFAULT")
    )
    error_message = "Lee las trazas del Runtime del booking agent (<runtime>.DEFAULT)."
  }

  assert {
    condition = (
      aws_cloudwatch_log_group.agent_eval[0].name == "/genaipocs/dev/agent-eval"
      && aws_cloudwatch_log_group.agent_eval[0].retention_in_days == 7
      && contains(aws_bedrockagentcore_online_evaluation_config.booking[0].data_source_config[0].cloudwatch_logs[0].log_group_names, "/genaipocs/dev/agent-eval")
    )
    error_message = "Canal de evaluación (12.P6): log group propio de 7 días entre las fuentes de la evaluación."
  }

  assert {
    condition = (
      data.aws_iam_policy_document.online_eval_trust.statement[0].principals[*].identifiers == tolist([toset(["bedrock-agentcore.amazonaws.com"])])
      && toset(data.aws_iam_policy_document.online_eval_trust.statement[0].condition[*].variable) == toset(["aws:SourceAccount", "aws:ResourceAccount", "aws:SourceArn"])
    )
    error_message = "Solo AgentCore, en nombre de esta cuenta y de sus evaluadores y configuraciones."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.online_eval[0].statement :
      alltrue([for action in statement.actions : startswith(action, "logs:")])
    ])
    error_message = "Solo Logs: los evaluadores predefinidos no necesitan bedrock:InvokeModel en el rol."
  }
}
