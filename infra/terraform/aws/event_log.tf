# Pasada 3.P7, log tipo Kafka en AWS: MSK Serverless con autenticación IAM (sin usuarios ni
# claves), para el broker `kafka` del indexer (INDEXER__BROKER=kafka). Desactivado por defecto
# (event_log_enabled = false). **Caro para estar encendido**: ~0,75 $/h por clúster más
# 0,0015 $/h por partición y el tráfico (~550 $/mes): solo efímero (apply → probar → destroy).
#
# - Privado: solo se llega desde la VPC (ECS en la fase 13 o un bastión), no desde el portátil.
# - Los temas no los crea Terraform: las APIs de temas de MSK (CreateTopic) son solo para
#   clústeres provisionados. Los crea `scripts/provision_kafka_topics.py --apply` (AdminClient,
#   idempotente) desde dentro de la VPC.
# - El cliente firma un token IAM (`aws-msk-iam-sasl-signer-python`, adapters/kafka_auth.py) y
#   la política `kafka-cluster:*` limita qué temas y grupos puede usar.

locals {
  event_log = var.event_log_enabled ? 1 : 0
  # ARN de temas y grupos: los del clúster cambiando el tipo de recurso.
  msk_topics = local.event_log == 1 ? "${replace(aws_msk_serverless_cluster.log[0].arn, ":cluster/", ":topic/")}/knowledge.documents*" : ""
  msk_groups = local.event_log == 1 ? "${replace(aws_msk_serverless_cluster.log[0].arn, ":cluster/", ":group/")}/knowledge.documents*" : ""
}

resource "aws_security_group" "event_log" {
  count       = local.event_log
  name        = "${local.name}-event-log"
  description = "MSK Serverless: Kafka con IAM (9098) solo desde la VPC."
  vpc_id      = data.aws_vpc.default[0].id

  ingress {
    from_port   = 9098
    to_port     = 9098
    protocol    = "tcp"
    cidr_blocks = [data.aws_vpc.default[0].cidr_block]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_msk_serverless_cluster" "log" {
  count        = local.event_log
  cluster_name = "${local.name}-log"
  # 13.3: ~0,75 $/h solo por existir; el barrido lo borra al caducar.
  tags = local.ephemeral_tags

  vpc_config {
    subnet_ids         = data.aws_subnets.default[0].ids
    security_group_ids = [aws_security_group.event_log[0].id]
  }

  client_authentication {
    sasl {
      iam {
        enabled = true
      }
    }
  }
}

# Worker del indexer: lee y escribe knowledge.documents y su DLQ con el grupo de los workers (y
# los de relectura, knowledge.documents.replay-*). Se adjuntará a su task role en la fase 13.
data "aws_iam_policy_document" "event_log_client" {
  count = local.event_log

  statement {
    sid       = "Connect"
    actions   = ["kafka-cluster:Connect", "kafka-cluster:DescribeCluster"]
    resources = [aws_msk_serverless_cluster.log[0].arn]
  }

  statement {
    sid = "IndexerTopics"
    actions = [
      "kafka-cluster:DescribeTopic",
      "kafka-cluster:ReadData",
      "kafka-cluster:WriteData",
    ]
    resources = [local.msk_topics]
  }

  statement {
    sid       = "IndexerGroups"
    actions   = ["kafka-cluster:DescribeGroup", "kafka-cluster:AlterGroup"]
    resources = [local.msk_groups]
  }
}

resource "aws_iam_policy" "event_log_client" {
  count  = local.event_log
  name   = "${local.name}-event-log-client"
  policy = data.aws_iam_policy_document.event_log_client[0].json
}

# Quien ejecuta scripts/provision_kafka_topics.py: crear y describir los temas del indexer.
data "aws_iam_policy_document" "event_log_admin" {
  count = local.event_log

  statement {
    sid       = "Connect"
    actions   = ["kafka-cluster:Connect", "kafka-cluster:DescribeCluster"]
    resources = [aws_msk_serverless_cluster.log[0].arn]
  }

  statement {
    sid       = "CreateIndexerTopics"
    actions   = ["kafka-cluster:CreateTopic", "kafka-cluster:DescribeTopic"]
    resources = [local.msk_topics]
  }
}

resource "aws_iam_policy" "event_log_admin" {
  count  = local.event_log
  name   = "${local.name}-event-log-admin"
  policy = data.aws_iam_policy_document.event_log_admin[0].json
}
