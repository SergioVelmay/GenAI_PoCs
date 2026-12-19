# Fase 13.1: plan simulado (sin credenciales, sin red, sin coste) del bucket del estado remoto.
#
#   terraform test   (en infra/terraform/aws-bootstrap; lo ejecuta la CI)

mock_provider "aws" {
  mock_resource "aws_s3_bucket" {
    defaults = {
      arn = "arn:aws:s3:::genaipocs-dev-tfstate-0000"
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
