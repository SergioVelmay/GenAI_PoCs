# Pasada 8.P3: plan simulado (sin credenciales, sin red, sin coste) del permiso de Comprehend para
# el detector de PII. `terraform validate` no evalúa los recursos con count = 0; este plan sí.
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

run "comprehend_disabled_by_default" {
  command = plan

  assert {
    condition     = length(aws_iam_role_policy.comprehend_pii) == 0 && output.comprehend_pii == null
    error_message = "Sin comprehend_pii_enabled no hay permiso ni output."
  }
}

run "no_agent_roles_means_no_policy" {
  command = plan

  variables {
    comprehend_pii_enabled = true
  }

  assert {
    condition     = length(aws_iam_role_policy.comprehend_pii) == 0 && length(output.comprehend_pii.roles) == 0
    error_message = "Sin runtime ni workers no hay a quién dar el permiso."
  }

  assert {
    condition     = output.comprehend_pii.region == "eu-north-1"
    error_message = "COMPREHEND__REGION sale de la región del módulo."
  }
}

run "every_agent_role_gets_only_detect_pii" {
  command = plan

  variables {
    comprehend_pii_enabled  = true
    agentcore_enabled       = true
    agentcore_container_uri = "000000000000.dkr.ecr.eu-north-1.amazonaws.com/genaipocs-booking:test"
    queue_workers_enabled   = true
    queue_worker_image      = "000000000000.dkr.ecr.eu-north-1.amazonaws.com/genaipocs-orchestrator:test"
  }

  assert {
    condition     = toset(keys(aws_iam_role_policy.comprehend_pii)) == toset(["agentcore_runtime", "queue_worker_task"])
    error_message = "El permiso va al runtime del agente y a los workers de la cola."
  }

  assert {
    condition = (
      data.aws_iam_policy_document.comprehend_pii[0].statement[0].actions == toset(["comprehend:DetectPiiEntities"])
      && data.aws_iam_policy_document.comprehend_pii[0].statement[0].resources == toset(["*"])
    )
    error_message = "Solo DetectPiiEntities (la acción no admite permisos por recurso)."
  }
}
