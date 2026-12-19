terraform {
  required_version = ">= 1.10"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
  }

  # Fase 14 B.1: este módulo crea el Storage del estado remoto y después guarda en él su propio
  # estado. La primera vez no existe: se aplica con un `backend_override.tf` local (ignorado por
  # Git) y luego se migra con `terraform init -migrate-state -backend-config=backend.hcl`.
  backend "azurerm" {}
}

provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
  # Sin claves de cuenta: el plano de datos de Storage, con Entra ID.
  storage_use_azuread = true
  # azurerm 5.x ya no registra ~60 resource providers al arrancar (antes, `legacy`): solo los que
  # se listan. La suscripción nueva de la 14 B no tenía Microsoft.Storage registrado.
  resource_provider_registrations = "none"
  resource_providers_to_register  = ["Microsoft.Storage"]
}
