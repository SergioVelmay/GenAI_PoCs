output "state_bucket" {
  description = "Bucket del estado: va a infra/terraform/aws/backend.s3.tfbackend (ignorado por Git)."
  value       = aws_s3_bucket.tfstate.bucket
}

output "region" {
  value = var.region
}
