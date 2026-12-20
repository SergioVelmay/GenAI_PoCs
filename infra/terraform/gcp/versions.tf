terraform {
  required_version = ">= 1.10"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.10"
    }
    # Recursos en preview (Agent Gateway, Agent Registry...) en fases posteriores de la pasada.
    google-beta = {
      source  = "hashicorp/google-beta"
      version = "~> 8.10"
    }
    # 15.2: zip del código del barrido para Cloud Run functions.
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
    # 15.2: espera a que se propaguen los permisos del build antes de crear la función.
    time = {
      source  = "hashicorp/time"
      version = "~> 0.13"
    }
  }

  # Fase 15.1: estado en Cloud Storage, con bloqueo nativo del backend gcs (en AWS, S3 con
  # use_lockfile; en Azure, Blob Storage con lease). Configuración parcial: el bucket (creado con
  # gcloud antes del primer init, docs/fase-15-gcp.md) se pasa al inicializar:
  #   terraform init -backend-config="bucket=<proyecto>-tfstate"
  # La CI y terraform test inicializan con -backend=false: no lo necesitan.
  backend "gcs" {
    prefix = "infra/gcp"
  }
}

# Credenciales: ADC de usuario (`gcloud auth application-default login` con CLOUDSDK_CONFIG
# aislado) o la cuenta de servicio de la CI por Workload Identity Federation. Nunca claves JSON.
provider "google" {
  project = var.project_id
  region  = var.region

  # Con ADC de usuario, APIs como Billing Budgets exigen un proyecto de cuota explícito: sin
  # esto devuelven 403 aunque el usuario tenga permisos sobre la cuenta de facturación.
  billing_project       = var.project_id
  user_project_override = true

  default_labels = local.labels
}

provider "google-beta" {
  project               = var.project_id
  region                = var.region
  billing_project       = var.project_id
  user_project_override = true
  default_labels        = local.labels
}
