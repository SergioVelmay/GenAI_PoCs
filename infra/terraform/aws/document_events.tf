# Pasada 3.P5, "documento publicado" en AWS: el partner sube o borra un fichero en el bucket de
# documentos, S3 avisa a EventBridge y una regla lo deja en la cola del indexer
# (knowledge-documents), que lo traduce a un `sync` (services/indexer/src/indexer/events.py).
# Desactivado por defecto (document_events_enabled = false). Coste ~0 $: los eventos de S3 en el
# bus por defecto son gratis y las entregas de EventBridge a SQS, también; se paga el
# almacenamiento del bucket y las peticiones a SQS (primer millón al mes gratis).
#
# Mismo cableado que el E2E de la 3.P4 contra el AWS Emulator
# (services/indexer/tests/test_storage_events_emulator.py).

locals {
  document_events = var.document_events_enabled ? 1 : 0
}

# Bucket propio y no el del carril A (`docs`): la KB de Bedrock sincroniza el bucket entero.
resource "aws_s3_bucket" "documents" {
  count  = local.document_events
  bucket = "${local.name}-documents-${data.aws_caller_identity.current.account_id}"
}

resource "aws_s3_bucket_public_access_block" "documents" {
  count                   = local.document_events
  bucket                  = aws_s3_bucket.documents[0].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Todas las notificaciones del bucket a EventBridge; la regla elige cuáles van a la cola.
resource "aws_s3_bucket_notification" "documents" {
  count       = local.document_events
  bucket      = aws_s3_bucket.documents[0].id
  eventbridge = true
}

resource "aws_cloudwatch_event_rule" "document_published" {
  count       = local.document_events
  name        = "${local.name}-document-published"
  description = "Altas y borrados del bucket de documentos -> cola del indexer (sync)."
  event_pattern = jsonencode({
    source        = ["aws.s3"]
    "detail-type" = ["Object Created", "Object Deleted"]
    detail = {
      bucket = { name = [aws_s3_bucket.documents[0].bucket] }
    }
  })
}

resource "aws_cloudwatch_event_target" "document_published" {
  count     = local.document_events
  rule      = aws_cloudwatch_event_rule.document_published[0].name
  target_id = "indexer-queue"
  arn       = aws_sqs_queue.knowledge.arn
}

# EventBridge escribe en la cola con su principal de servicio, pero solo desde esta regla
# (confused deputy: aws:SourceArn).
data "aws_iam_policy_document" "knowledge_queue" {
  count = local.document_events

  statement {
    sid       = "DocumentPublishedEvents"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.knowledge.arn]

    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [aws_cloudwatch_event_rule.document_published[0].arn]
    }
  }
}

resource "aws_sqs_queue_policy" "knowledge" {
  count     = local.document_events
  queue_url = aws_sqs_queue.knowledge.id
  policy    = data.aws_iam_policy_document.knowledge_queue[0].json
}
