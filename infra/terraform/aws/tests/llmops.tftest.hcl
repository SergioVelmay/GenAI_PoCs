# Pasada 12.P4: plan simulado (sin credenciales, sin red, sin coste) de la MLflow App serverless y
# de la política de LLMOps. `terraform validate` no evalúa los recursos con count = 0; este plan sí.
# Los ARN se conocen tras el apply: `override_during = plan` los fija en el plan.
# La App no entra en tests-emulator: el emulador 1.0.569 no implementa DeleteMlflowApp.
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
      arn = "arn:aws:iam::000000000000:role/genaipocs-dev-mlflow-app"
    }
  }

  mock_resource "aws_s3_bucket" {
    override_during = plan
    defaults = {
      arn = "arn:aws:s3:::genaipocs-dev-mlflow-000000000000"
    }
  }

  mock_resource "aws_iam_policy" {
    override_during = plan
    defaults = {
      arn = "arn:aws:iam::000000000000:policy/genaipocs-dev-llmops"
    }
  }

  mock_resource "aws_sagemaker_mlflow_app" {
    override_during = plan
    defaults = {
      arn = "arn:aws:sagemaker:eu-north-1:000000000000:mlflow-app/app-test"
    }
  }
}

variables {
  budget_email = "alertas@genaipocs.example"
}

run "llmops_disabled_by_default" {
  command = plan

  assert {
    condition = (
      length(aws_sagemaker_mlflow_app.llmops) == 0
      && length(aws_iam_policy.llmops) == 0
      && output.sagemaker_mlflow_app_arn == null
      && output.llmops_policy_arn == null
    )
    error_message = "Sin llmops_enabled no hay App, bucket, roles ni política."
  }
}

run "mlflow_app_is_private_and_registers_no_models" {
  command = plan

  variables {
    llmops_enabled = true
  }

  assert {
    condition = (
      aws_s3_bucket.mlflow[0].bucket == "genaipocs-dev-mlflow-000000000000"
      && aws_sagemaker_mlflow_app.llmops[0].artifact_store_uri == "s3://genaipocs-dev-mlflow-000000000000/artifacts"
    )
    error_message = "El bucket lleva el id de cuenta (nombres de S3 globales) y es el almacén de la App."
  }

  assert {
    condition = (
      aws_s3_bucket_public_access_block.mlflow[0].block_public_acls
      && aws_s3_bucket_public_access_block.mlflow[0].restrict_public_buckets
    )
    error_message = "El bucket de la App no es público."
  }

  assert {
    condition = (
      aws_sagemaker_mlflow_app.llmops[0].model_registration_mode == "AutoModelRegistrationDisabled"
      && aws_sagemaker_mlflow_app.llmops[0].account_default_status == "DISABLED"
    )
    error_message = "Sin registro de modelos y sin ser la App por defecto de la cuenta."
  }

  assert {
    condition = (
      data.aws_iam_policy_document.mlflow_app_trust.statement[0].principals[*].identifiers == tolist([toset(["sagemaker.amazonaws.com"])])
      && data.aws_iam_policy_document.mlflow_app_trust.statement[0].condition[*].variable == tolist(["aws:SourceAccount"])
    )
    error_message = "Solo SageMaker asume el rol de la App, y en nombre de esta cuenta."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.mlflow_app[0].statement :
      alltrue([for resource in statement.resources : startswith(resource, "arn:aws:s3:::genaipocs-dev-mlflow-000000000000")])
    ])
    error_message = "El rol de la App solo toca su bucket (la guía de AWS da \"*\")."
  }

  assert {
    condition     = output.sagemaker_mlflow_app_arn == "arn:aws:sagemaker:eu-north-1:000000000000:mlflow-app/app-test"
    error_message = "El ARN de la App se publica para LLMOPS__SAGEMAKER_MLFLOW_ARN."
  }
}

run "llmops_policy_is_scoped_to_prompts_and_the_app" {
  command = plan

  variables {
    llmops_enabled = true
  }

  assert {
    condition = (
      data.aws_iam_policy_document.llmops[0].statement[2].actions == toset(["sagemaker:CallMlflowAppApi", "sagemaker:DescribeMlflowApp", "sagemaker:CreatePresignedMlflowAppUrl"])
      && data.aws_iam_policy_document.llmops[0].statement[2].resources == toset(["arn:aws:sagemaker:eu-north-1:000000000000:mlflow-app/app-test"])
    )
    error_message = "La API de MLflow (CallMlflowAppApi) solo sobre esta App; nada de sagemaker-mlflow:*."
  }

  assert {
    condition = (
      data.aws_iam_policy_document.llmops[0].statement[1].resources == toset(["arn:aws:bedrock:eu-north-1:000000000000:prompt/*"])
      && !contains(data.aws_iam_policy_document.llmops[0].statement[1].actions, "bedrock:DeletePrompt")
    )
    error_message = "Los prompts, solo los de esta cuenta y región, y sin borrar versiones publicadas."
  }

  assert {
    condition     = data.aws_iam_policy_document.llmops[0].statement[0].actions == toset(["bedrock:CreatePrompt", "bedrock:ListPrompts"])
    error_message = "Con \"*\" solo lo que no admite recurso: crear un prompt y listar el catálogo."
  }

  assert {
    condition     = output.llmops_policy_arn == aws_iam_policy.llmops[0].arn
    error_message = "La política se publica para adjuntarla a la identidad de BEDROCK__PROFILE."
  }
}
