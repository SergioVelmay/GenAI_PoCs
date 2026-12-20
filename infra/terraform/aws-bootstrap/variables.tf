variable "region" {
  description = "Región del proyecto de AWS (fase 13.1: la cuenta de la nueva experiencia solo tiene eu-north-1)."
  type        = string
  default     = "eu-north-1"
}

variable "profile" {
  description = "Perfil de AWS CLI (aws login). null = cadena de credenciales por defecto (OIDC en CI)."
  type        = string
  default     = null
}

variable "project" {
  type    = string
  default = "genaipocs"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "noncurrent_version_days" {
  description = "Días que se guardan las versiones antiguas del estado antes de borrarse."
  type        = number
  default     = 30
}

# ---------- Fase 13.2: OIDC de GitHub Actions ----------

variable "github_repository" {
  description = "Repositorio <dueño>/<nombre> cuyos workflows pueden asumir los roles de la CI (claim sub de GitHub)."
  type        = string
  default     = "SergioVelmay/GenAI_PoCs"
}

# Los nombres se pueden renombrar o volver a registrar; los IDs numéricos, no (los mismos que en GCP).
variable "github_repository_id" {
  description = "gh api repos/<owner>/<repo> --jq .id"
  type        = string
  default     = "1405357932"
}

variable "github_owner_id" {
  description = "gh api repos/<owner>/<repo> --jq .owner.id"
  type        = string
  default     = "42042494"
}

variable "github_apply_environment" {
  description = "Environment de GitHub (con aprobación y solo main) del único job que puede asumir el rol de apply."
  type        = string
  default     = "aws-apply"
}

variable "state_key" {
  description = "Clave del estado de infra/terraform/aws en el bucket (la misma que en backend.s3.tfbackend)."
  type        = string
  default     = "aws/terraform.tfstate"
}
