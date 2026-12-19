# Pasada 3.P7: plan simulado (sin credenciales, sin red, sin coste) del log tipo Kafka en AWS:
# MSK Serverless con IAM, privado en la VPC por defecto, y las políticas del worker y del admin.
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

  mock_resource "aws_msk_serverless_cluster" {
    override_during = plan
    defaults = {
      arn                        = "arn:aws:kafka:eu-north-1:000000000000:cluster/genaipocs-dev-log/0123-abcd-s1"
      bootstrap_brokers_sasl_iam = "boot-x.c1.kafka-serverless.eu-north-1.amazonaws.com:9098"
    }
  }
}

variables {
  budget_email = "alertas@genaipocs.example"
}

run "event_log_disabled_by_default" {
  command = plan

  assert {
    condition     = length(aws_msk_serverless_cluster.log) == 0 && output.event_log == null
    error_message = "Sin event_log_enabled no hay clúster (~0,75 $/h) ni output."
  }

  assert {
    condition     = length(data.aws_vpc.default) == 0
    error_message = "Sin log ni workers no se consulta la VPC."
  }
}

run "serverless_cluster_with_iam_only_reachable_from_the_vpc" {
  command = plan

  variables {
    event_log_enabled = true
  }

  assert {
    condition     = aws_msk_serverless_cluster.log[0].client_authentication[0].sasl[0].iam[0].enabled
    error_message = "Autenticación IAM: sin usuarios ni claves."
  }

  assert {
    condition = (
      tolist(aws_msk_serverless_cluster.log[0].vpc_config[0].subnet_ids) == tolist(["subnet-a", "subnet-b", "subnet-c"])
      && one(aws_security_group.event_log[0].ingress).from_port == 9098
      && one(one(aws_security_group.event_log[0].ingress).cidr_blocks) == "172.31.0.0/16"
    )
    error_message = "Privado: solo el puerto IAM (9098) y desde la VPC."
  }

  assert {
    condition = (
      local.msk_topics == "arn:aws:kafka:eu-north-1:000000000000:topic/genaipocs-dev-log/0123-abcd-s1/knowledge.documents*"
      && local.msk_groups == "arn:aws:kafka:eu-north-1:000000000000:group/genaipocs-dev-log/0123-abcd-s1/knowledge.documents*"
    )
    error_message = "El worker solo usa los temas y grupos del indexer (workers, DLQ y relecturas)."
  }

  assert {
    condition     = output.event_log.bootstrap_servers == "boot-x.c1.kafka-serverless.eu-north-1.amazonaws.com:9098"
    error_message = "El output es el valor de KAFKA__BOOTSTRAP_SERVERS."
  }
}
