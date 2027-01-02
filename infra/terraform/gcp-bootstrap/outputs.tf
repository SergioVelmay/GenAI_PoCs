output "workload_identity_provider" {
  description = "Secreto GCP_WIF_PROVIDER del repositorio (lleva el número del proyecto)."
  value       = google_iam_workload_identity_pool_provider.github.name
}

output "service_accounts" {
  description = "Secretos GCP_PLAN_SERVICE_ACCOUNT (repositorio) y GCP_APPLY_SERVICE_ACCOUNT (environment gcp-apply)."
  value       = { for key, account in google_service_account.ci : key => account.email }
}
