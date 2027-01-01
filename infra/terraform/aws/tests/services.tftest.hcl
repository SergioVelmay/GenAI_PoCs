# Fase 13.7: plan simulado (sin credenciales, sin red, sin coste) del edge y el retrieval en ECS
# Fargate: apagados por defecto, sin abrir a internet, imágenes por digest y todo lo que cobra por
# hora marcado como efímero.
#
#   terraform test   (en infra/terraform/aws; lo ejecuta la CI)

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "000000000000"
      arn        = "arn:aws:iam::000000000000:user/genaipocs-test"
    }
  }

  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}"
    }
  }

  mock_data "aws_vpc" {
    defaults = {
      id         = "vpc-0123456789abcdef0"
      cidr_block = "172.31.0.0/16"
    }
  }

  mock_data "aws_subnets" {
    defaults = {
      ids = ["subnet-a", "subnet-b", "subnet-c"]
    }
  }

  mock_data "aws_subnet" {
    defaults = {
      cidr_block = "172.31.0.0/20"
    }
  }

  mock_resource "aws_cognito_user_pool" {
    override_during = plan
    defaults = {
      id = "eu-north-1_Prueba"
    }
  }

  mock_resource "aws_cognito_user_pool_client" {
    override_during = plan
    defaults = {
      id = "cliente-de-prueba"
    }
  }

  mock_resource "aws_iam_role" {
    override_during = plan
    defaults = {
      arn = "arn:aws:iam::000000000000:role/genaipocs-test"
    }
  }

  mock_resource "aws_security_group" {
    override_during = plan
    defaults = {
      id = "sg-0123456789abcdef0"
    }
  }
}

variables {
  budget_email = "alertas@genaipocs.example"
}

run "services_disabled_by_default" {
  command = plan

  assert {
    condition     = length(aws_ecs_service.services) == 0 && length(aws_lb.services) == 0 && length(aws_cognito_user_pool.services) == 0
    error_message = "ECS y el balanceador cobran por hora: desactivados por defecto."
  }
}

run "services_behind_the_load_balancer" {
  command = plan

  variables {
    services_enabled     = true
    services_client_cidr = "203.0.113.7/32"
    edge_image           = "ghcr.io/sergiovelmay/genaipocs-edge-api@sha256:0000000000000000000000000000000000000000000000000000000000000000"
    retrieval_image      = "ghcr.io/sergiovelmay/genaipocs-retrieval@sha256:1111111111111111111111111111111111111111111111111111111111111111"
    ephemeral_expires_on = "2027-01-01T20:00:00Z"
  }

  assert {
    condition     = alltrue([for rule in aws_security_group.services_alb[0].ingress : rule.cidr_blocks == tolist(["203.0.113.7/32"])])
    error_message = "El balanceador solo debe aceptar la IP de quien prueba."
  }

  assert {
    condition     = alltrue([for rule in aws_security_group.services_tasks[0].ingress : length(coalesce(rule.cidr_blocks, [])) == 0 && length(rule.security_groups) == 1])
    error_message = "A las tareas solo debe llegar el balanceador, aunque tengan IP pública."
  }

  assert {
    condition = alltrue([
      for tags in concat([aws_lb.services[0].tags, aws_ecs_cluster.services[0].tags], [for service in aws_ecs_service.services : service.tags]) :
      tags.layer == "ephemeral" && tags.expires_on == "2027-01-01T20:00:00Z"
    ])
    error_message = "Lo que cobra por hora debe caducar: si no, el barrido no lo borra."
  }

  assert {
    condition     = length(aws_lb.services[0].subnets) == 2
    error_message = "Dos zonas: el mínimo del balanceador; una tercera suma otra IPv4 de pago."
  }

  assert {
    condition = alltrue([
      for task in aws_ecs_task_definition.services :
      jsondecode(task.container_definitions)[0].command == ["--forwarded-allow-ips", "172.31.0.0/20,172.31.0.0/20"]
    ])
    error_message = "uvicorn solo debe fiarse de X-Forwarded-For desde las subredes del balanceador."
  }

  assert {
    condition = alltrue([
      for name, value in {
        EDGE__AUTH               = "jwt"
        EDGE__AUDIENCE           = "cliente-de-prueba"
        EDGE__ISSUER             = "https://cognito-idp.eu-north-1.amazonaws.com/eu-north-1_Prueba"
        EDGE__RETRIEVAL_STRATEGY = "vector"
        EDGE__CASES_BACKEND      = "disabled"
        RETRIEVAL__BACKEND       = "s3_vectors"
        TELEMETRY__EXPORTER      = "none"
      } : contains(jsondecode(aws_ecs_task_definition.services["edge"].container_definitions)[0].environment, { name = name, value = value })
    ])
    error_message = "Variables del edge: JWT de Cognito, S3 Vectors solo con vector y casos apagados."
  }

  assert {
    condition     = !contains(aws_cognito_user_pool_client.services[0].write_attributes, "custom:plan")
    error_message = "Un cliente no puede subirse el plan."
  }

  assert {
    condition     = alltrue([for task in aws_ecs_task_definition.services : length(jsondecode(task.container_definitions)) == 1])
    error_message = "Sin observabilidad no hay sidecar."
  }
}

run "collector_sidecar_with_observability" {
  command = plan

  variables {
    services_enabled      = true
    observability_enabled = true
    services_client_cidr  = "203.0.113.7/32"
    edge_image            = "ghcr.io/sergiovelmay/genaipocs-edge-api@sha256:0000000000000000000000000000000000000000000000000000000000000000"
    retrieval_image       = "ghcr.io/sergiovelmay/genaipocs-retrieval@sha256:1111111111111111111111111111111111111111111111111111111111111111"
  }

  assert {
    condition = alltrue([
      for task in aws_ecs_task_definition.services :
      jsondecode(task.container_definitions)[1].name == "collector"
      && jsondecode(task.container_definitions)[0].dependsOn[0].containerName == "collector"
      && length(task.container_definitions) < 65536
    ])
    error_message = "El collector debe ser sidecar y pararse después de la aplicación; la definición no pasa de 64 KB."
  }
}

run "services_reject_an_image_by_tag" {
  command = plan

  variables {
    services_enabled     = true
    services_client_cidr = "203.0.113.7/32"
    edge_image           = "ghcr.io/sergiovelmay/genaipocs-edge-api:aws-latest"
    retrieval_image      = "ghcr.io/sergiovelmay/genaipocs-retrieval@sha256:1111111111111111111111111111111111111111111111111111111111111111"
  }

  expect_failures = [aws_ecs_task_definition.services]
}

run "services_reject_an_open_load_balancer" {
  command = plan

  variables {
    services_enabled     = true
    services_client_cidr = "0.0.0.0/0"
    edge_image           = "ghcr.io/sergiovelmay/genaipocs-edge-api@sha256:0000000000000000000000000000000000000000000000000000000000000000"
    retrieval_image      = "ghcr.io/sergiovelmay/genaipocs-retrieval@sha256:1111111111111111111111111111111111111111111111111111111111111111"
  }

  expect_failures = [aws_lb.services]
}
