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
