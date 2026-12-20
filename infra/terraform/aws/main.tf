# Fase 3, carril B en AWS: cola de indexación + almacén vectorial S3 Vectors.
# Coste en reposo ~0 $: SQS y S3 Vectors se pagan por uso; no hay capacidad reservada.

locals {
  name = "${var.project}-${var.environment}"

  # Fase 13.3: lo que cobra solo por existir sobrescribe la etiqueta layer = base de default_tags.
  # El barrido (sweeper.tf) lo borra al caducar expires_on o si el gasto pasa del umbral; sin
  # expires_on lo trata como caducado. Las mismas etiquetas que en Azure (14 A.9).
  ephemeral_tags = merge(
    { layer = "ephemeral" },
    var.ephemeral_expires_on == "" ? {} : { expires_on = var.ephemeral_expires_on },
  )
}

data "aws_caller_identity" "current" {}

# ---------- Cola de indexación (equivale a knowledge.documents de RabbitMQ) ----------
# Sin el prefijo `<project>-<environment>`: el adaptador busca la cola por el topic lógico
# (`sqs.queue_name("knowledge.documents")` = `knowledge-documents`), igual que ElasticMQ en local y
# que Service Bus y Pub/Sub. Con el prefijo, el worker no la encontraba (QueueDoesNotExist).

resource "aws_sqs_queue" "knowledge_dlq" {
  name                      = "knowledge-documents-dlq"
  message_retention_seconds = 1209600 # 14 días: tiempo para investigar y reprocesar.
  sqs_managed_sse_enabled   = true
}

resource "aws_sqs_queue" "knowledge" {
  name                       = "knowledge-documents"
  visibility_timeout_seconds = 60
  receive_wait_time_seconds  = 10 # Long polling por defecto: menos ReceiveMessage vacíos.
  sqs_managed_sse_enabled    = true

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.knowledge_dlq.arn
    maxReceiveCount     = var.max_deliveries
  })
}

# Solo la cola principal puede enviar mensajes a esta DLQ.
resource "aws_sqs_queue_redrive_allow_policy" "knowledge_dlq" {
  queue_url = aws_sqs_queue.knowledge_dlq.id
  redrive_allow_policy = jsonencode({
    redrivePermission = "byQueue"
    sourceQueueArns   = [aws_sqs_queue.knowledge.arn]
  })
}

# ---------- Almacén vectorial (carril B) ----------

resource "aws_s3vectors_vector_bucket" "knowledge" {
  vector_bucket_name = "${local.name}-knowledge-vectors"
}

resource "aws_s3vectors_index" "knowledge" {
  vector_bucket_name = aws_s3vectors_vector_bucket.knowledge.vector_bucket_name
  index_name         = "knowledge"
  data_type          = "float32"
  dimension          = var.embedding_dimensions
  distance_metric    = "cosine"

  # El texto del chunk no cabe en los 2 KB filtrables: se guarda como no filtrable.
  metadata_configuration {
    non_filterable_metadata_keys = ["text"]
  }
}

# ---------- Permisos mínimos del worker del indexer ----------
# Se adjuntará al task role de ECS en la fase 13; aquí queda definida y revisable.

data "aws_iam_policy_document" "indexer_worker" {
  statement {
    sid = "ConsumeQueue"
    actions = [
      "sqs:ReceiveMessage",
      "sqs:DeleteMessage",
      "sqs:ChangeMessageVisibility",
      "sqs:GetQueueUrl",
      "sqs:GetQueueAttributes",
    ]
    resources = [aws_sqs_queue.knowledge.arn]
  }

  statement {
    sid       = "DeadLetterPermanentErrors"
    actions   = ["sqs:SendMessage", "sqs:GetQueueUrl"]
    resources = [aws_sqs_queue.knowledge_dlq.arn]
  }

  statement {
    sid       = "WriteVectors"
    actions   = ["s3vectors:PutVectors", "s3vectors:DeleteVectors", "s3vectors:QueryVectors", "s3vectors:GetVectors"]
    resources = [aws_s3vectors_index.knowledge.index_arn]
  }

  statement {
    sid       = "Embeddings"
    actions   = ["bedrock:InvokeModel"]
    resources = ["arn:aws:bedrock:${var.region}::foundation-model/amazon.titan-embed-text-v2:0"]
  }

  # Claim-check (3.P5): el worker descarga del bucket de documentos lo que avisa el evento.
  dynamic "statement" {
    for_each = aws_s3_bucket.documents
    content {
      sid       = "ReadPublishedDocuments"
      actions   = ["s3:GetObject"]
      resources = ["${statement.value.arn}/*"]
    }
  }
}

resource "aws_iam_policy" "indexer_worker" {
  name   = "${local.name}-indexer-worker"
  policy = data.aws_iam_policy_document.indexer_worker.json
}

# ---------- Guardarraíl de coste ----------

# Fase 13.1 (checkpoint S→13): presupuesto mensual en BRUTO de todo el gasto (monthly): 1 € de la
# capa base + 31 € de la efímera (crédito del plan Free, recalculado en la 13.2). Lo lee el barrido
# (sweeper.tf) para borrar la capa efímera por encima del umbral; sus avisos reales también lo
# despiertan por SNS.
#
# Sin presupuesto de la capa base (quitado en la 13.3): filtrar por la etiqueta layer exige
# activarla como etiqueta de asignación de costes, y en una cuenta miembro de una organización
# solo puede hacerlo la cuenta pagadora. El coste de la capa base se mide en Cost Explorer por
# servicio un día sin nada efímero encendido (docs/fase-13-aws.md).
#
# En bruto (include_credit = false): con el plan Free, el crédito deja el coste neto en 0 y las
# alertas no saltarían nunca; agotar el crédito suspende la cuenta. Mismo criterio que el
# presupuesto de GCP (EXCLUDE_ALL_CREDITS). AWS Budgets es gratis (sin acciones) y solo admite
# USD: los topes se fijan en euros y se convierten (14 A.4).

locals {
  budgets = {
    monthly = { limit_eur = var.budget_limit_eur }
  }
}

resource "aws_budgets_budget" "this" {
  for_each = local.budgets

  # Explícito (en AWS es el mismo valor que pone el provider): sin él, con
  # skip_requesting_account_id (tests-emulator, G→13.3) la API recibe un accountId vacío.
  account_id   = data.aws_caller_identity.current.account_id
  name         = "${local.name}-${each.key}"
  budget_type  = "COST"
  limit_amount = format("%.2f", each.value.limit_eur / var.eur_per_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_types {
    include_credit = false
    include_refund = false
  }

  dynamic "notification" {
    for_each = toset(var.budget_alert_thresholds)
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      notification_type          = "ACTUAL"
      subscriber_email_addresses = [var.budget_email]
      # 13.3: el aviso despierta al barrido sin esperar a su hora.
      subscriber_sns_topic_arns = var.sweeper_enabled ? [aws_sns_topic.sweeper_budget[0].arn] : null
    }
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.budget_email]
  }

  # Budgets comprueba que puede publicar en el tema al guardar el aviso.
  depends_on = [aws_sns_topic_policy.sweeper_budget]
}
