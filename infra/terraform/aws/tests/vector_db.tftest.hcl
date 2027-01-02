# Pasada 4.P3: plan simulado (sin credenciales, sin red, sin coste) de Aurora PostgreSQL
# serverless para PgRetrieval: pausa a 0 ACU, IAM, TLS obligatorio y acceso solo desde una IP.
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

  mock_resource "aws_rds_cluster" {
    override_during = plan
    defaults = {
      cluster_resource_id = "cluster-ABCDEFGHIJKLMNOP"
      endpoint            = "genaipocs-dev-vector-db.cluster-x.eu-north-1.rds.amazonaws.com"
      port                = 5432
      master_user_secret  = [{ secret_arn = "arn:aws:secretsmanager:eu-north-1:000000000000:secret:rds-x", kms_key_id = "", secret_status = "active" }]
    }
  }

  mock_resource "aws_cloudformation_stack" {
    override_during = plan
    defaults = {
      outputs = {
        Host       = "genaipocs-dev-vector-db.cluster-y.eu-north-1.rds.amazonaws.com"
        Port       = "5432"
        ResourceId = "cluster-EXPRESS"
      }
    }
  }
}

variables {
  budget_email = "alertas@genaipocs.example"
}

run "vector_db_disabled_by_default" {
  command = plan

  assert {
    condition     = length(aws_rds_cluster.vector_db) == 0 && output.vector_db == null
    error_message = "Sin vector_db_enabled no hay clúster ni output."
  }
}

run "vector_db_needs_a_client_ip" {
  command = plan

  variables {
    vector_db_enabled     = true
    vector_db_client_cidr = "0.0.0.0/0"
  }

  expect_failures = [aws_security_group.vector_db]
}

run "serverless_aurora_with_iam_tls_and_a_single_ip" {
  command = plan

  variables {
    vector_db_enabled     = true
    vector_db_client_cidr = "203.0.113.7/32"
  }

  assert {
    condition = (
      aws_rds_cluster.vector_db[0].iam_database_authentication_enabled
      && aws_rds_cluster.vector_db[0].manage_master_user_password
      && aws_rds_cluster.vector_db[0].storage_encrypted
    )
    error_message = "Aurora con IAM, contraseña maestra en Secrets Manager y cifrado."
  }

  assert {
    condition = (
      one(aws_rds_cluster.vector_db[0].serverlessv2_scaling_configuration).min_capacity == 0
      && one(aws_rds_cluster.vector_db[0].serverlessv2_scaling_configuration).seconds_until_auto_pause == 300
      && aws_rds_cluster_instance.vector_db[0].instance_class == "db.serverless"
    )
    error_message = "Serverless con pausa a 0 ACU tras 5 minutos."
  }

  assert {
    condition = (
      aws_rds_cluster_parameter_group.vector_db[0].family == "aurora-postgresql17"
      && aws_rds_cluster.vector_db[0].engine_version == "17.12"
      && one(aws_rds_cluster_parameter_group.vector_db[0].parameter).name == "rds.force_ssl"
      && one(aws_rds_cluster_parameter_group.vector_db[0].parameter).value == "1"
    )
    error_message = "TLS obligatorio: el token IAM viaja como contraseña."
  }

  assert {
    condition = (
      one(aws_security_group.vector_db[0].ingress).from_port == 5432
      && tolist(one(aws_security_group.vector_db[0].ingress).cidr_blocks) == tolist(["203.0.113.7/32"])
      && aws_rds_cluster_instance.vector_db[0].publicly_accessible
    )
    error_message = "Pública solo para la IP de quien prueba."
  }

  assert {
    condition = (
      output.vector_db.user == "genaipocs_app"
      && output.vector_db.host == "genaipocs-dev-vector-db.cluster-x.eu-north-1.rds.amazonaws.com"
    )
    error_message = "El output da POSTGRES__HOST y POSTGRES__USER."
  }
}

# Fase 13.3: el almacenamiento de Aurora cobra aunque esté en pausa: capa efímera con caducidad.
run "aurora_is_ephemeral_with_expiry" {
  command = plan

  variables {
    vector_db_enabled     = true
    vector_db_client_cidr = "203.0.113.7/32"
    ephemeral_expires_on  = "2026-12-21T20:00:00Z"
  }

  assert {
    condition = alltrue([
      for tags in [aws_rds_cluster.vector_db[0].tags, aws_rds_cluster_instance.vector_db[0].tags] :
      tags["layer"] == "ephemeral" && tags["expires_on"] == "2026-12-21T20:00:00Z"
    ])
    error_message = "Clúster e instancia con layer = ephemeral y expires_on (los borra el barrido)."
  }
}

# Fase 13.6: el plan Free solo admite la configuración exprés (pila de CloudFormation, sin VPC).
run "express_aurora_for_the_free_plan" {
  command = plan

  variables {
    vector_db_enabled    = true
    vector_db_express    = true
    ephemeral_expires_on = "2026-12-27T20:00:00Z"
  }

  assert {
    condition = (
      length(aws_rds_cluster.vector_db) == 0 && length(aws_security_group.vector_db) == 0
      && length(aws_cloudformation_stack.vector_db_express) == 1
    )
    error_message = "Exprés sustituye al clúster en VPC: no conviven."
  }

  assert {
    condition = (
      jsondecode(aws_cloudformation_stack.vector_db_express[0].template_body).Resources.Cluster.Properties.WithExpressConfiguration
      && jsondecode(aws_cloudformation_stack.vector_db_express[0].template_body).Resources.Cluster.Properties.ServerlessV2ScalingConfiguration.MinCapacity == 0
      && jsondecode(aws_cloudformation_stack.vector_db_express[0].template_body).Resources.Cluster.Properties.ServerlessV2ScalingConfiguration.MaxCapacity <= 4
    )
    error_message = "Pausa a 0 y como mucho 4 ACU, el tope del plan Free."
  }

  assert {
    condition = (
      jsondecode(aws_cloudformation_stack.vector_db_express[0].template_body).Resources.Cluster.DeletionPolicy == "Delete"
      && aws_cloudformation_stack.vector_db_express[0].tags["layer"] == "ephemeral"
    )
    error_message = "Efímero: sin instantánea al borrar (el defecto de CloudFormation) y con etiqueta de caducidad."
  }

  assert {
    condition = (
      output.vector_db.host == "genaipocs-dev-vector-db.cluster-y.eu-north-1.rds.amazonaws.com"
      && output.vector_db.port == 5432 && output.vector_db.master_secret_arn == null
    )
    error_message = "El output da el endpoint de la pila y ningún secreto."
  }
}
