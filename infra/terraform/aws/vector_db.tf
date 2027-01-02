# Pasada 4.P3, carril B de retrieval en AWS: Aurora PostgreSQL serverless con pgvector para
# `PgRetrieval` (RETRIEVAL__BACKEND=pgvector) y el indexer (INDEXER__VECTOR_STORE=pgvector).
# Desactivado por defecto (vector_db_enabled = false). Coste: con 0 ACU en pausa solo se paga el
# almacenamiento y la E/S (céntimos con el corpus); encendida, 0,14 $ por ACU y hora en eu-north-1
# (máx. 2; API de precios, 27-12-2026).
#
# - Pausa a 0 ACU tras 5 minutos sin conexiones: un pool con conexiones ociosas la mantiene
#   despierta (y la reanudación tarda ~15 s).
# - Público solo para `vector_db_client_cidr` (tu IP /32) y con TLS obligatorio
#   (`rds.force_ssl`): no hay red privada hasta la fase 13. Sin acceso desde 0.0.0.0/0.
# - Sin contraseñas de aplicación: autenticación IAM (token de 15 min firmado en local,
#   adapters/postgres/auth.py). El usuario maestro lo guarda Secrets Manager
#   (`manage_master_user_password`, nunca en el estado ni en el .env) y solo sirve para dar de alta
#   el usuario IAM una vez: `CREATE ROLE <usuario> LOGIN; GRANT rds_iam TO <usuario>;`.
# - pgvector viene con Aurora: la migración 0003 hace `CREATE EXTENSION vector`.

#
# El plan Free de AWS no admite este clúster (FreeTierRestrictionError, medido en la 13.6): con
# `vector_db_express = true` se crea el de vector_db_express.tf (configuración exprés) en su lugar.

locals {
  vector_db         = var.vector_db_enabled && !var.vector_db_express ? 1 : 0
  vector_db_express = var.vector_db_enabled && var.vector_db_express ? 1 : 0
  # Lo que usan la política y el output, venga de donde venga el clúster.
  vector_db_resource_id = !var.vector_db_enabled ? "" : (
    var.vector_db_express ? aws_cloudformation_stack.vector_db_express[0].outputs["ResourceId"] : aws_rds_cluster.vector_db[0].cluster_resource_id
  )
}

resource "aws_db_subnet_group" "vector_db" {
  count      = local.vector_db
  name       = "${local.name}-vector-db"
  subnet_ids = data.aws_subnets.default[0].ids
}

resource "aws_security_group" "vector_db" {
  count       = local.vector_db
  name        = "${local.name}-vector-db"
  description = "Aurora PostgreSQL: 5432 solo desde la IP de quien prueba (vector_db_client_cidr)."
  vpc_id      = data.aws_vpc.default[0].id

  ingress {
    from_port   = 5432
    to_port     = 5432
    protocol    = "tcp"
    cidr_blocks = [var.vector_db_client_cidr]
  }

  lifecycle {
    precondition {
      condition     = can(cidrhost(var.vector_db_client_cidr, 0)) && var.vector_db_client_cidr != "0.0.0.0/0"
      error_message = "vector_db_client_cidr debe ser tu IP pública con máscara (p. ej. 203.0.113.7/32), nunca 0.0.0.0/0."
    }
  }
}

resource "aws_rds_cluster_parameter_group" "vector_db" {
  count  = local.vector_db
  name   = "${local.name}-vector-db"
  family = "aurora-postgresql${split(".", var.vector_db_engine_version)[0]}"

  # El token IAM viaja como contraseña: sin TLS no se acepta la conexión.
  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
}

resource "aws_rds_cluster" "vector_db" {
  count                               = local.vector_db
  cluster_identifier                  = "${local.name}-vector-db"
  engine                              = "aurora-postgresql"
  engine_mode                         = "provisioned" # Serverless v2 se declara como provisioned.
  engine_version                      = var.vector_db_engine_version
  database_name                       = "genaipocs"
  master_username                     = "genaipocsadmin"
  manage_master_user_password         = true
  iam_database_authentication_enabled = true
  storage_encrypted                   = true
  db_subnet_group_name                = aws_db_subnet_group.vector_db[0].name
  vpc_security_group_ids              = [aws_security_group.vector_db[0].id]
  db_cluster_parameter_group_name     = aws_rds_cluster_parameter_group.vector_db[0].name
  backup_retention_period             = 1
  # Efímero: destroy sin instantánea final ni protección (los datos se regeneran con la ingesta).
  skip_final_snapshot = true
  deletion_protection = false
  apply_immediately   = true
  # 13.3: el almacenamiento cobra aunque esté en pausa; el barrido lo borra al caducar.
  tags = local.ephemeral_tags

  serverlessv2_scaling_configuration {
    min_capacity             = 0
    max_capacity             = 2
    seconds_until_auto_pause = 300
  }
}

resource "aws_rds_cluster_instance" "vector_db" {
  count               = local.vector_db
  identifier          = "${local.name}-vector-db-1"
  cluster_identifier  = aws_rds_cluster.vector_db[0].id
  instance_class      = "db.serverless"
  engine              = aws_rds_cluster.vector_db[0].engine
  engine_version      = aws_rds_cluster.vector_db[0].engine_version
  publicly_accessible = true
  tags                = local.ephemeral_tags
}

# Quien conecta como `vector_db_user` (el worker y el servicio de retrieval en la fase 13; tú
# mientras pruebas): `rds-db:connect` solo para ese usuario de este clúster.
data "aws_iam_policy_document" "vector_db_connect" {
  count = var.vector_db_enabled ? 1 : 0

  statement {
    sid     = "ConnectAsAppUser"
    actions = ["rds-db:connect"]
    resources = [
      "arn:aws:rds-db:${var.region}:${data.aws_caller_identity.current.account_id}:dbuser:${local.vector_db_resource_id}/${var.vector_db_user}",
    ]
  }
}

resource "aws_iam_policy" "vector_db_connect" {
  count  = var.vector_db_enabled ? 1 : 0
  name   = "${local.name}-vector-db-connect"
  policy = data.aws_iam_policy_document.vector_db_connect[0].json
}
