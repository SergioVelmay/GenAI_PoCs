terraform {
  required_version = ">= 1.10"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.7"
    }
    # Recursos ARM que azurerm aún no modela (servidores MCP de APIM).
    azapi = {
      source  = "Azure/azapi"
      version = "~> 2.0"
    }
  }

  # Fase 14 B.1: estado remoto en Blob Storage con bloqueo por lease (infra/terraform/azure-state).
  #   terraform init -backend-config=backend.hcl
  # La CI usa `init -backend=false`. La 14 A (workspace creditos, otra suscripción) sigue en local
  # con un backend_override.tf ignorado por Git.
  backend "azurerm" {}
}

provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
  # El proveedor usa Entra ID también para el plano de datos de Storage (sin claves de cuenta).
  storage_use_azuread = true
  # azurerm 5.x (14 B.1) ya no registra ~60 resource providers al arrancar: solo estos, los que usa
  # el módulo. Registrar no cuesta nada; en una suscripción nueva, sin esto el apply falla con
  # MissingSubscriptionRegistration. Un servicio nuevo en el módulo añade aquí su namespace.
  resource_provider_registrations = "none"
  resource_providers_to_register = [
    "Microsoft.ApiCenter",
    "Microsoft.ApiManagement",
    "Microsoft.App",
    "Microsoft.AppConfiguration",
    "Microsoft.CognitiveServices",
    "Microsoft.Consumption",
    "Microsoft.DBforPostgreSQL",
    "Microsoft.DocumentDB",
    "Microsoft.EventGrid",
    "Microsoft.EventHub",
    "Microsoft.Insights",
    "Microsoft.KeyVault",
    "Microsoft.MachineLearningServices",
    "Microsoft.ManagedIdentity",
    "Microsoft.Network", # 14 B.5: VNet y subred de Container Apps.
    "Microsoft.OperationalInsights",
    "Microsoft.Search",
    "Microsoft.ServiceBus",
    "Microsoft.Storage",
    "Microsoft.Web",
  ]
}
