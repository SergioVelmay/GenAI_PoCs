# Fase 14 B.1: configuración parcial del backend (terraform init -backend-config=backend.hcl).
# Nada secreto: el acceso es con Entra ID (Storage Blob Data Contributor), sin claves de cuenta.
storage_account_name = "stgenaipocsdevtfswc002"
container_name       = "tfstate"
key                  = "azure-state.tfstate"
use_azuread_auth     = true
