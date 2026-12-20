variable "subscription_id" {
  description = "Suscripción de Azure (az account show --query id -o tsv)."
  type        = string
}

variable "location" {
  description = "Región del Storage del estado (la misma que el resto del proyecto)."
  type        = string
  default     = "swedencentral"
}

variable "instance" {
  # Misma convención CAF que infra/terraform/azure. En la 14 B, 002: los nombres globales con 001
  # siguen ocupados por la capa base de la 14 A, en otra suscripción.
  description = "Número de instancia de la convención CAF (001, 002...)."
  type        = string
  default     = "002"
  validation {
    condition     = can(regex("^[0-9]{3}$", var.instance))
    error_message = "instance debe tener 3 dígitos (p. ej. 002)."
  }
}

variable "project" {
  type    = string
  default = "genaipocs"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "state_writers" {
  # Quien ejecuta Terraform ya recibe el rol; aquí, otras identidades (la de la CI con OIDC, más
  # adelante). Object IDs de Entra ID.
  description = "Object IDs que, además de quien aplica, pueden leer y escribir el estado."
  type        = list(string)
  default     = []
}
