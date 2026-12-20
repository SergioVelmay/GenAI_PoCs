# Fase 13.2: GitHub Actions entra en AWS sin claves (OIDC) con dos roles.
#
#   Azure (14 B)                         AWS (13)                                 GCP (15)
#   federated credential en Entra ID     proveedor OIDC de IAM + rol con          Workload Identity Federation
#   (app registration o identidad        AssumeRoleWithWebIdentity                (pool + proveedor + cuenta
#   gestionada)                                                                   de servicio suplantada)
#
# GitHub firma un token OIDC por job (`permissions: id-token: write`); STS lo cambia por
# credenciales de 1 h del rol si el token cumple la política de confianza: emisor de GitHub,
# audiencia sts.amazonaws.com y `sub` con el repositorio y el contexto del job. Sin claves de
# acceso guardadas en GitHub que puedan filtrarse o caducar.
#
#   plan   PR de este repositorio y la rama main  ReadOnlyAccess + escribir solo el .tflock
#                                                 − lo que cobra o consume (Deny explícito)
#   apply  solo el environment aws-apply          AdministratorAccess menos lo que protege la CI
#          (aprobación de Sergio, rama main)      y el estado (denegaciones explícitas)
#
# Va en el bootstrap y no en el módulo aws: la identidad de la CI no puede depender del estado
# que esa misma CI planifica (mismo motivo que el módulo azure-identity). Capa base: IAM no cobra.

locals {
  github_oidc_host = "token.actions.githubusercontent.com"

  # El repo usa el `sub` inmutable de GitHub (use_immutable_subject, `gh api
  # repos/<dueño>/<repo>/actions/oidc/customization/sub`): repo:<dueño>@<id>/<repo>@<id>:<contexto>.
  # Con los IDs numéricos, un repositorio homónimo creado tras un renombrado no hereda el acceso
  # (lo mismo que la condición por IDs de GCP).
  github_repo_parts = split("/", var.github_repository)
  github_sub_prefix = "repo:${local.github_repo_parts[0]}@${var.github_owner_id}/${local.github_repo_parts[1]}@${var.github_repository_id}"
  plan_subjects = [
    "${local.github_sub_prefix}:pull_request",
    "${local.github_sub_prefix}:ref:refs/heads/main",
  ]
  apply_subjects = ["${local.github_sub_prefix}:environment:${var.github_apply_environment}"]

  state_lock_arn = "${aws_s3_bucket.tfstate.arn}/${var.state_key}.tflock"
}

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://${local.github_oidc_host}"
  client_id_list = ["sts.amazonaws.com"]
  # Sin thumbprint_list: IAM valida el certificado de GitHub con sus propias CA de confianza.
}

# Confianza: StringEquals en aud y StringLike/StringEquals en sub. Sin la condición de sub,
# cualquier repositorio de GitHub podría asumir el rol con un token válido.
resource "aws_iam_role" "github_plan" {
  name                 = "${local.name}-github-plan"
  description          = "terraform plan de infra/terraform/aws desde GitHub Actions (PR y main)."
  max_session_duration = 3600

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "GitHubActionsPlan"
      Effect    = "Allow"
      Action    = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Condition = {
        StringEquals = {
          "${local.github_oidc_host}:aud" = "sts.amazonaws.com"
          "${local.github_oidc_host}:sub" = local.plan_subjects
        }
      }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "github_plan_readonly" {
  role       = aws_iam_role.github_plan.name
  policy_arn = "arn:aws:iam::aws:policy/ReadOnlyAccess"
}

# El plan toma el bloqueo del estado (use_lockfile): escribe y borra el .tflock y nada más.
resource "aws_iam_role_policy" "github_plan_state_lock" {
  name = "estado-solo-bloqueo"
  role = aws_iam_role.github_plan.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid      = "BloqueoDelEstado"
      Effect   = "Allow"
      Action   = ["s3:PutObject", "s3:DeleteObject"]
      Resource = local.state_lock_arn
    }]
  })
}

# ReadOnlyAccess (v193, medido el 20-12-2026) incluye acciones que cobran o tienen efectos:
# consultas a la KB y a S3 Vectors, guardrails, modelos con clave de API (bearer token) y recibir
# mensajes de SQS (los oculta a los consumidores). Un plan no las necesita: Deny explícito.
resource "aws_iam_role_policy" "github_plan_no_cost" {
  name = "sin-coste-ni-efectos"
  role = aws_iam_role.github_plan.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid    = "NadaQueCobreOConsuma"
      Effect = "Deny"
      Action = [
        "bedrock:Retrieve",
        "bedrock:AgenticRetrieveStream",
        "bedrock:GenerateQuery",
        "bedrock:InvokeGuardrailChecks",
        "bedrock:DetectGeneratedContent",
        "bedrock:CallWithBearerToken",
        "bedrock-mantle:CallWithBearerToken",
        "aws-external-anthropic:CallWithBearerToken",
        "bedrock-agentcore:RetrieveMemoryRecords",
        "agent-registry:InvokeRegistryMcp",
        "s3vectors:QueryVectors",
        "sqs:ReceiveMessage",
      ]
      Resource = "*"
    }]
  })
}

resource "aws_iam_role" "github_apply" {
  name                 = "${local.name}-github-apply"
  description          = "terraform apply de infra/terraform/aws desde el environment ${var.github_apply_environment}."
  max_session_duration = 3600

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "GitHubActionsApply"
      Effect    = "Allow"
      Action    = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Condition = {
        StringEquals = {
          "${local.github_oidc_host}:aud" = "sts.amazonaws.com"
          "${local.github_oidc_host}:sub" = local.apply_subjects
        }
      }
    }]
  })
}

# El módulo aws crea roles, políticas, buckets, colas, KB, AgentCore...: acotar a mano cada
# acción sería frágil. Siguiente paso si hiciera falta: un permissions boundary.
resource "aws_iam_role_policy_attachment" "github_apply_admin" {
  role       = aws_iam_role.github_apply.name
  policy_arn = "arn:aws:iam::aws:policy/AdministratorAccess"
}

# Un Deny explícito gana a cualquier Allow: lo que la CI nunca debe poder hacer aunque sea admin.
resource "aws_iam_role_policy" "github_apply_guardrails" {
  name = "limites-de-la-ci"
  role = aws_iam_role.github_apply.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # Ni tocar su propia identidad ni la del plan: no puede ampliar su confianza ni borrarse.
        Sid       = "NoTocarLaIdentidadDeLaCI"
        Effect    = "Deny"
        NotAction = ["iam:Get*", "iam:List*"]
        Resource = [
          aws_iam_openid_connect_provider.github.arn,
          aws_iam_role.github_plan.arn,
          aws_iam_role.github_apply.arn,
        ]
      },
      {
        # El bucket del estado lo gobierna este bootstrap (estado local), no la CI.
        Sid    = "NoTocarElBucketDelEstado"
        Effect = "Deny"
        Action = [
          "s3:DeleteBucket",
          "s3:DeleteBucketPolicy",
          "s3:PutBucketPolicy",
          "s3:PutBucketVersioning",
          "s3:PutLifecycleConfiguration",
          "s3:PutBucketPublicAccessBlock",
          "s3:PutBucketOwnershipControls",
          "s3:PutEncryptionConfiguration",
        ]
        Resource = aws_s3_bucket.tfstate.arn
      },
      {
        # Las versiones antiguas del estado son la copia de seguridad: solo caducan solas.
        Sid      = "NoBorrarVersionesDelEstado"
        Effect   = "Deny"
        Action   = "s3:DeleteObjectVersion"
        Resource = "${aws_s3_bucket.tfstate.arn}/*"
      },
      {
        # Ni credenciales de larga duración ni cambios de cuenta, organización o plan.
        Sid    = "NoCredencialesNiCuenta"
        Effect = "Deny"
        Action = [
          "iam:CreateUser",
          "iam:CreateAccessKey",
          "iam:CreateLoginProfile",
          "iam:UpdateLoginProfile",
          "account:*",
          "organizations:*",
          "freetier:*",
        ]
        Resource = "*"
      },
    ]
  })
}
