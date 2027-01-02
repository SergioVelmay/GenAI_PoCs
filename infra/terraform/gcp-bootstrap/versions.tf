terraform {
  required_version = ">= 1.10"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.10"
    }
  }

  # Mismo bucket que infra/terraform/gcp, con otro prefijo que la CI no puede leer ni escribir:
  #   terraform init -backend-config="bucket=<proyecto>-tfstate"
  backend "gcs" {
    prefix = "infra/gcp-bootstrap"
  }
}

# Lo aplica una persona con su ADC de usuario (CLOUDSDK_CONFIG aislado), nunca la CI.
provider "google" {
  project               = var.project_id
  region                = var.region
  billing_project       = var.project_id
  user_project_override = true
}
