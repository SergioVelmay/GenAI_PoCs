# Pasada 3.P5: plan simulado (sin credenciales, sin red, sin coste) del aviso "documento
# publicado": bucket -> EventBridge -> cola del indexer. El apply real está en tests-emulator/.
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
}

variables {
  budget_email = "alertas@genaipocs.example"
}

run "document_events_disabled_by_default" {
  command = plan

  assert {
    condition     = length(aws_s3_bucket.documents) == 0 && length(aws_sqs_queue_policy.knowledge) == 0 && output.document_events == null
    error_message = "Sin document_events_enabled no hay bucket, regla, política de cola ni output."
  }
}

run "bucket_notifies_eventbridge_and_the_rule_feeds_the_indexer_queue" {
  command = plan

  variables {
    document_events_enabled = true
  }

  assert {
    condition     = aws_s3_bucket.documents[0].bucket == "genaipocs-dev-documents-000000000000"
    error_message = "Bucket propio (no el del carril A) y con la cuenta en el nombre (global)."
  }

  assert {
    condition = (
      aws_s3_bucket_notification.documents[0].eventbridge
      && aws_s3_bucket_public_access_block.documents[0].block_public_policy
    )
    error_message = "El bucket avisa a EventBridge y no es público."
  }

  assert {
    condition = (
      jsondecode(aws_cloudwatch_event_rule.document_published[0].event_pattern).source == ["aws.s3"]
      && tolist(jsondecode(aws_cloudwatch_event_rule.document_published[0].event_pattern)["detail-type"]) == tolist(["Object Created", "Object Deleted"])
    )
    error_message = "La regla solo deja pasar altas y borrados de S3 (el worker los traduce a sync)."
  }

  assert {
    condition     = output.document_events.bucket == "genaipocs-dev-documents-000000000000"
    error_message = "El output es el valor de DOCUMENTS__S3_BUCKET."
  }
}
