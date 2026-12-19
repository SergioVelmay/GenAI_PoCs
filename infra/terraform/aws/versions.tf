terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.72"
    }
  }

  # Fase 13.1: estado en S3 con bloqueo nativo (use_lockfile, sin DynamoDB). Configuración parcial:
  # el bucket lo crea infra/terraform/aws-bootstrap y su nombre va en backend.s3.tfbackend
  # (ignorado por Git; plantilla en backend.s3.tfbackend.example):
  #   terraform init -backend-config=backend.s3.tfbackend
  # La CI y los tests no lo usan: terraform init -backend=false.
  backend "s3" {}
}

provider "aws" {
  region  = var.region
  profile = var.profile

  default_tags {
    tags = {
      project     = var.project
      environment = var.environment
      managed_by  = "terraform"
      # Política de limpieza (cloud_sweeper, 14 A.9): base = coste 0 en reposo, el barrido no la
      # borra. Lo que cobra por existir lo sobrescribe con layer = ephemeral + expires_on (13.3).
      layer = "base"
    }
  }
}
