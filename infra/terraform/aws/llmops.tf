# Pasada 12.P4, LLMOps en AWS: MLflow App serverless de SageMaker para los A/B (12.P3) y permisos
# para publicar los prompts en Bedrock Prompt Management (12.P1).
# Desactivado por defecto (llmops_enabled = false). Sin coste en reposo: la MLflow App serverless
# no cobra por horas (el tracking server clásico, sí) y el bucket guarda unos KB.
# Outputs para LLMOPS__SAGEMAKER_MLFLOW_ARN y la política de quien publica y experimenta.
#
# Equivalencias: en Azure, un workspace de Azure ML (llmops.tf del módulo de Azure); en GCP,
# Vertex AI Experiments y el registro de prompts no necesitan recursos (roles/aiplatform.user).
# Los prompts de Bedrock no se crean aquí: los crea `rag_evals.llmops.prompts publish --store aws`
# (su contenido vive en Git, con candado); Terraform solo da el permiso.
#
# Hueco del AWS Emulator 1.0.569: CreateMlflowApp funciona, pero la App se queda en `Creating` y
# DeleteMlflowApp responde NotImplemented, así que no entra en tests-emulator (se prueba con
# mock_provider en tests/llmops.tftest.hcl).

locals {
  llmops = var.llmops_enabled ? 1 : 0
}

# ---------- Almacén de artefactos de la App (obligatorio aunque el cliente no suba nada) ----------

resource "aws_s3_bucket" "mlflow" {
  count = local.llmops
  # Los nombres de bucket S3 son globales: se añade el id de cuenta.
  bucket = "${local.name}-mlflow-${data.aws_caller_identity.current.account_id}"
  # Solo metadatos regenerables: los runs se pueden repetir y los informes están en Git.
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "mlflow" {
  count                   = local.llmops
  bucket                  = aws_s3_bucket.mlflow[0].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "mlflow" {
  count  = local.llmops
  bucket = aws_s3_bucket.mlflow[0].id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# ---------- Rol de servicio que usa la App (mientras exista, no solo al crearla) ----------

data "aws_iam_policy_document" "mlflow_app_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["sagemaker.amazonaws.com"]
    }
    # Diputado confundido: solo SageMaker en nombre de esta cuenta. Sin aws:SourceArn: la
    # documentación de las MLflow Apps no dice que lo envíe, y si falta, ArnLike deniega.
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_iam_role" "mlflow_app" {
  count              = local.llmops
  name               = "${local.name}-mlflow-app"
  assume_role_policy = data.aws_iam_policy_document.mlflow_app_trust.json
}

# La guía de AWS da s3:Get*, Put* y List* sobre "*" y permisos del Model Registry. Aquí, solo
# este bucket y sin Model Registry (model_registration_mode desactivado: no se registran modelos).
data "aws_iam_policy_document" "mlflow_app" {
  count = local.llmops
  statement {
    sid       = "Bucket"
    actions   = ["s3:List*", "s3:GetBucketLocation"]
    resources = [aws_s3_bucket.mlflow[0].arn]
  }
  statement {
    sid       = "Objects"
    actions   = ["s3:Get*", "s3:Put*", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.mlflow[0].arn}/*"]
  }
}

resource "aws_iam_role_policy" "mlflow_app" {
  count  = local.llmops
  name   = "mlflow-app"
  role   = aws_iam_role.mlflow_app[0].id
  policy = data.aws_iam_policy_document.mlflow_app[0].json
}

resource "aws_sagemaker_mlflow_app" "llmops" {
  count              = local.llmops
  name               = "${local.name}-llmops"
  artifact_store_uri = "s3://${aws_s3_bucket.mlflow[0].bucket}/artifacts"
  role_arn           = aws_iam_role.mlflow_app[0].arn
  # Los A/B registran métricas y decisiones, no modelos.
  model_registration_mode = "AutoModelRegistrationDisabled"
  # No es la App por defecto de la cuenta: el cliente la elige por ARN (LLMOPS__SAGEMAKER_MLFLOW_ARN).
  account_default_status = "DISABLED"

  # Sin permisos en el rol, la App se crearía pero fallaría al escribir en S3.
  depends_on = [aws_iam_role_policy.mlflow_app]
}

# ---------- Política para quien publica prompts y registra experimentos ----------
# Se adjunta a la identidad de BEDROCK__PROFILE en local y, en la fase 13, a la del pipeline.

data "aws_iam_policy_document" "llmops" {
  count = local.llmops
  statement {
    # CreatePrompt no admite recurso y ListPrompts sin promptIdentifier lista todos.
    sid       = "PromptCatalog"
    actions   = ["bedrock:CreatePrompt", "bedrock:ListPrompts"]
    resources = ["*"]
  }
  statement {
    # prompt/<id> y prompt/<id>:<versión>. Sin DeletePrompt: las versiones publicadas no se borran.
    sid = "Prompts"
    actions = [
      "bedrock:GetPrompt",
      "bedrock:ListPrompts",
      "bedrock:UpdatePrompt",
      "bedrock:CreatePromptVersion",
    ]
    resources = ["arn:aws:bedrock:${var.region}:${data.aws_caller_identity.current.account_id}:prompt/*"]
  }
  statement {
    # Las MLflow Apps se autorizan con una sola acción para toda la API REST de MLflow; las de
    # `sagemaker-mlflow:*` son de los tracking servers. URL prefirmada: abrir la UI de MLflow.
    sid = "MlflowApp"
    actions = [
      "sagemaker:CallMlflowAppApi",
      "sagemaker:DescribeMlflowApp",
      "sagemaker:CreatePresignedMlflowAppUrl",
    ]
    resources = [aws_sagemaker_mlflow_app.llmops[0].arn]
  }
}

resource "aws_iam_policy" "llmops" {
  count       = local.llmops
  name        = "${local.name}-llmops"
  description = "Publicar prompts en Bedrock Prompt Management y registrar A/B en la MLflow App (12.P4)."
  policy      = data.aws_iam_policy_document.llmops[0].json
}
