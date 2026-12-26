variable "gateway_app_id_uri" {
  description = "App ID URI del MCP Gateway: es el `aud` del token de entrada (MCP__GATEWAY_AUTH__AUDIENCE)."
  type        = string
  default     = "api://genaipocs-mcp-gateway"
}

variable "gateway_secret_enabled" {
  description = "Secreto de cliente del gateway para la prueba OBO desde local. En Container Apps, credencial federada."
  type        = bool
  default     = false
}

variable "gateway_secret_hours" {
  description = "Vida del secreto de la prueba, en horas (corta a propósito)."
  type        = number
  default     = 24

  validation {
    condition     = var.gateway_secret_hours >= 1 && var.gateway_secret_hours <= 168
    error_message = "El secreto de la prueba dura entre 1 hora y 7 días."
  }
}

variable "test_client_ids" {
  description = "Client IDs preautorizados para pedir el token del gateway (p. ej., la CLI de Azure en la prueba E2E)."
  type        = list(string)
  default     = []
}

variable "case_reviewer_object_ids" {
  description = "Object IDs (usuarios o identidades gestionadas) con el rol Reviews.Decide de la espera humana (14 B.7)."
  type        = list(string)
  default     = []
}
