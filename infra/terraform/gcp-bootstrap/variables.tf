variable "project_id" {
  description = "Proyecto de GCP, el mismo que en infra/terraform/gcp."
  type        = string
}

variable "billing_account" {
  description = "Cuenta de facturación (XXXXXX-XXXXXX-XXXXXX): el plan lee los presupuestos y el apply los cambia."
  type        = string

  validation {
    condition     = can(regex("^[0-9A-F]{6}-[0-9A-F]{6}-[0-9A-F]{6}$", var.billing_account))
    error_message = "Formato XXXXXX-XXXXXX-XXXXXX (hexadecimal en mayúsculas)."
  }
}

variable "region" {
  type    = string
  default = "europe-west4"
}

variable "project" {
  type    = string
  default = "genaipocs"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "state_prefix" {
  description = "Prefijo del estado de infra/terraform/gcp en el bucket <project_id>-tfstate: lo único que lee y escribe la CI."
  type        = string
  default     = "infra/gcp"
}

variable "github_repository" {
  description = "owner/repo que puede federarse."
  type        = string
  default     = "SergioVelmay/GenAI_PoCs"
}

# Los nombres se pueden renombrar o volver a registrar; los IDs numéricos, no: un repositorio
# homónimo creado tras un renombrado no hereda el acceso.
variable "github_repository_id" {
  description = "ID numérico del repositorio (gh api repos/<owner>/<repo> --jq .id): no cambia al renombrar."
  type        = string
  default     = "1405357932"
}

variable "github_owner_id" {
  description = "ID numérico del dueño (gh api repos/<owner>/<repo> --jq .owner.id)."
  type        = string
  default     = "42042494"
}

variable "github_apply_environment" {
  description = "Environment de GitHub con revisor obligatorio: el único contexto que obtiene la cuenta de apply."
  type        = string
  default     = "gcp-apply"
}

variable "act_as_accounts" {
  description = "Cuentas de servicio (account_id) que llevan los servicios que despliega la CI. Un servicio nuevo con cuenta propia se añade aquí antes de desplegarlo."
  type        = set(string)
  default = [
    "genaipocs-dev-app",
    "genaipocs-dev-a2a-knowledge",
    "genaipocs-dev-mcp-catalog",
    "genaipocs-dev-mcp-gw",
    "genaipocs-dev-mcp-refunds",
    "genaipocs-dev-mcp-ticketing",
    "genaipocs-dev-sweeper",
    "genaipocs-dev-sweeper-build",
  ]
}
