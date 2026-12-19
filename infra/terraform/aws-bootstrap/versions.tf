terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.72"
    }
  }

  # Estado local a propósito (main.tf): es el módulo que crea el backend de los demás.
}

provider "aws" {
  region  = var.region
  profile = var.profile

  default_tags {
    tags = {
      project     = var.project
      environment = var.environment
      managed_by  = "terraform"
      layer       = "base" # política de limpieza (cloud_sweeper): coste 0 en reposo, no se borra
    }
  }
}
