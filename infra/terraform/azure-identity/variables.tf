variable "gateway_app_id_uri" {
  description = "App ID URI del MCP Gateway: es el `aud` del token de entrada (MCP__GATEWAY_AUTH__AUDIENCE)."
  type        = string
  # Vacío: api://<tenant>/genaipocs-mcp-gateway (la política de Entra exige el tenant, 14 B.7).
  default = ""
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

variable "gateway_federated_principal_id" {
  description = "Object ID de la identidad gestionada del gateway en Container Apps (output mcp_gateway_identity_principal_id del módulo azure). Vacío = sin credencial federada."
  type        = string
  default     = ""

  validation {
    condition     = var.gateway_federated_principal_id == "" || can(regex("^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", var.gateway_federated_principal_id))
    error_message = "Un object ID (GUID en minúsculas), no el client ID ni el nombre."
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

variable "a2a_orchestrator_principal_id" {
  description = "Object ID de la identidad gestionada del orquestador (output a2a_identity_principal_id del módulo azure): la única con el rol cases:handle de los especialistas A2A. Vacío = sin asignar."
  type        = string
  default     = ""

  validation {
    condition     = var.a2a_orchestrator_principal_id == "" || can(regex("^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", var.a2a_orchestrator_principal_id))
    error_message = "Un object ID (GUID en minúsculas), no el client ID ni el nombre."
  }
}
