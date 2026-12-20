# Fase 13.1 y 13.2: plan simulado (sin credenciales, sin red, sin coste) del bucket del estado remoto
# y de la identidad OIDC de GitHub Actions.
#
#   terraform test   (en infra/terraform/aws-bootstrap; lo ejecuta la CI)

# Los ARN se conocen tras el apply: `override_during = plan` los fija en el plan para poder leer
# las políticas ya renderizadas (13.2).
mock_provider "aws" {
  mock_resource "aws_s3_bucket" {
    override_during = plan
    defaults = {
      arn = "arn:aws:s3:::genaipocs-dev-tfstate-0000"
    }
  }

  mock_resource "aws_iam_openid_connect_provider" {
    override_during = plan
    defaults = {
      arn = "arn:aws:iam::000000000000:oidc-provider/token.actions.githubusercontent.com"
    }
  }

  mock_resource "aws_iam_role" {
    override_during = plan
    defaults = {
      arn = "arn:aws:iam::000000000000:role/mock"
    }
  }

  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}"
    }
  }
}

run "private_versioned_encrypted_state_bucket" {
  # plan y no apply: prevent_destroy impide el destroy con el que termina el test.
  command = plan

  assert {
    condition     = startswith(aws_s3_bucket.tfstate.bucket_prefix, "genaipocs-dev-tfstate-")
    error_message = "Prefijo <project>-<environment>-tfstate-; S3 añade el sufijo único."
  }

  assert {
    condition     = aws_s3_bucket_versioning.tfstate.versioning_configuration[0].status == "Enabled"
    error_message = "Versionado activo para recuperar un estado roto."
  }

  assert {
    condition     = one(aws_s3_bucket_server_side_encryption_configuration.tfstate.rule).apply_server_side_encryption_by_default[0].sse_algorithm == "AES256"
    error_message = "SSE-S3 (sin coste de KMS)."
  }

  assert {
    condition = alltrue([
      aws_s3_bucket_public_access_block.tfstate.block_public_acls,
      aws_s3_bucket_public_access_block.tfstate.block_public_policy,
      aws_s3_bucket_public_access_block.tfstate.ignore_public_acls,
      aws_s3_bucket_public_access_block.tfstate.restrict_public_buckets,
    ])
    error_message = "El bucket del estado nunca es público."
  }

  assert {
    condition     = aws_s3_bucket_lifecycle_configuration.tfstate.rule[0].noncurrent_version_expiration[0].noncurrent_days == 30
    error_message = "Las versiones antiguas caducan a los 30 días."
  }
}

run "github_oidc_roles" {
  command = plan

  variables {
    github_repository = "SergioVelmay/GenAI_PoCs"
  }

  assert {
    condition     = aws_iam_openid_connect_provider.github.url == "https://token.actions.githubusercontent.com" && tolist(aws_iam_openid_connect_provider.github.client_id_list) == tolist(["sts.amazonaws.com"])
    error_message = "Proveedor OIDC de GitHub con audiencia sts.amazonaws.com."
  }

  assert {
    condition = jsondecode(aws_iam_role.github_plan.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == [
      "repo:SergioVelmay@42042494/GenAI_PoCs@1405357932:pull_request",
      "repo:SergioVelmay@42042494/GenAI_PoCs@1405357932:ref:refs/heads/main",
    ]
    error_message = "El plan solo lo asumen las PR del repositorio y la rama main (sub inmutable exacto, con IDs, sin comodines)."
  }

  assert {
    condition     = jsondecode(aws_iam_role.github_apply.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == ["repo:SergioVelmay@42042494/GenAI_PoCs@1405357932:environment:aws-apply"]
    error_message = "El apply solo lo asume un job del environment aws-apply (con aprobación)."
  }

  assert {
    condition = alltrue([
      for r in [aws_iam_role.github_plan, aws_iam_role.github_apply] :
      jsondecode(r.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:aud"] == "sts.amazonaws.com"
    ])
    error_message = "Los dos roles exigen la audiencia sts.amazonaws.com."
  }

  assert {
    condition     = aws_iam_role_policy_attachment.github_plan_readonly.policy_arn == "arn:aws:iam::aws:policy/ReadOnlyAccess"
    error_message = "El plan es de solo lectura."
  }

  assert {
    condition     = jsondecode(aws_iam_role_policy.github_plan_state_lock.policy).Statement[0].Resource == "arn:aws:s3:::genaipocs-dev-tfstate-0000/aws/terraform.tfstate.tflock"
    error_message = "El plan solo escribe el .tflock del estado de aws."
  }

  assert {
    condition = (
      jsondecode(aws_iam_role_policy.github_plan_no_cost.policy).Statement[0].Effect == "Deny" &&
      length(setintersection(
        toset(jsondecode(aws_iam_role_policy.github_plan_no_cost.policy).Statement[0].Action),
        toset(["bedrock:Retrieve", "s3vectors:QueryVectors", "sqs:ReceiveMessage", "bedrock:CallWithBearerToken"]),
      )) == 4
    )
    error_message = "El plan no puede consultar la KB ni S3 Vectors, invocar con bearer token ni recibir de SQS."
  }

  assert {
    condition = toset([for s in jsondecode(aws_iam_role_policy.github_apply_guardrails.policy).Statement : s.Sid]) == toset([
      "NoTocarLaIdentidadDeLaCI", "NoTocarElBucketDelEstado", "NoBorrarVersionesDelEstado", "NoCredencialesNiCuenta",
    ])
    error_message = "El apply lleva las cuatro denegaciones explícitas."
  }

  assert {
    condition     = alltrue([for s in jsondecode(aws_iam_role_policy.github_apply_guardrails.policy).Statement : s.Effect == "Deny"])
    error_message = "Los límites del apply son Deny (ganan a AdministratorAccess)."
  }
}
