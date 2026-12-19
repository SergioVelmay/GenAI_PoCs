# Fase 13.1: bucket S3 del estado remoto de infra/terraform/aws.
#
#   Azure (14 A)                      AWS (13)                                GCP (15)
#   estado local (workspace creditos) S3 con bloqueo nativo (use_lockfile)    Cloud Storage
#
# Es el huevo y la gallina del backend remoto: este módulo crea el bucket con estado LOCAL (se
# queda en esta carpeta, ignorado por Git; no borrarlo) y el módulo de AWS guarda el suyo dentro.
# Sin DynamoDB: desde Terraform 1.10 el bloqueo es un fichero .tflock en el propio bucket.
#
# Capa base (coste 0 en reposo): S3 cobra por GB guardado y por petición; un estado de Terraform
# son kilobytes (céntimos al mes). Versionado para recuperar un estado roto; las versiones
# antiguas caducan a los 30 días para que no crezca.

locals {
  name = "${var.project}-${var.environment}"
}

resource "aws_s3_bucket" "tfstate" {
  # Nombre único global: S3 añade un sufijo aleatorio al prefijo. El nombre final se lee con
  # `terraform output -raw state_bucket` y va al fichero de backend (ignorado por Git).
  bucket_prefix = "${local.name}-tfstate-"

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_versioning" "tfstate" {
  bucket = aws_s3_bucket.tfstate.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "tfstate" {
  bucket = aws_s3_bucket.tfstate.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256" # SSE-S3: sin coste (KMS cobraría por clave y por petición)
    }
  }
}

resource "aws_s3_bucket_public_access_block" "tfstate" {
  bucket                  = aws_s3_bucket.tfstate.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "tfstate" {
  bucket = aws_s3_bucket.tfstate.id

  rule {
    object_ownership = "BucketOwnerEnforced" # sin ACL: solo IAM decide quién lee el estado
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "tfstate" {
  bucket = aws_s3_bucket.tfstate.id

  rule {
    id     = "versiones-antiguas"
    status = "Enabled"

    filter {}

    noncurrent_version_expiration {
      noncurrent_days = var.noncurrent_version_days
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }

  depends_on = [aws_s3_bucket_versioning.tfstate]
}

# Solo TLS: el estado puede llevar valores sensibles.
data "aws_iam_policy_document" "tfstate_tls" {
  statement {
    sid       = "SoloTLS"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.tfstate.arn, "${aws_s3_bucket.tfstate.arn}/*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "tfstate" {
  bucket = aws_s3_bucket.tfstate.id
  policy = data.aws_iam_policy_document.tfstate_tls.json

  depends_on = [aws_s3_bucket_public_access_block.tfstate]
}
