output "state_bucket" {
  description = "Bucket del estado: va a infra/terraform/aws/backend.s3.tfbackend (ignorado por Git)."
  value       = aws_s3_bucket.tfstate.bucket
}

output "region" {
  value = var.region
}

# Fase 13.2: van a secretos de GitHub (AWS_PLAN_ROLE_ARN en el repo, AWS_APPLY_ROLE_ARN en el
# environment aws-apply), no al repo: llevan el ID de la cuenta.
output "github_plan_role_arn" {
  value = aws_iam_role.github_plan.arn
}

output "github_apply_role_arn" {
  value = aws_iam_role.github_apply.arn
}
