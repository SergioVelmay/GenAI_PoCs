# Fase 14 B.1: estado remoto del módulo en el Storage de infra/terraform/azure-state.
#   terraform init -backend-config=backend.hcl
# Cada workspace es un blob aparte (`genaipocs-azure.tfstateenv:<workspace>`; `default` = la
# suscripción personal). Nada secreto: acceso con Entra ID, sin claves de cuenta.
# El estado de la 14 A (workspace `creditos`) sigue local en la carpeta principal del repo, con un
# `backend_override.tf` (ignorado por Git): ver docs/fase-14-b-azure-personal.md.
storage_account_name = "stgenaipocsdevtfswc002"
container_name       = "tfstate"
key                  = "genaipocs-azure.tfstate"
use_azuread_auth     = true
