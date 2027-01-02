# 13.4: tabla de checkpoints de LangGraph. Plan simulado (sin credenciales ni coste).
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

run "checkpoints_table_is_on_demand_with_ttl_and_caps" {
  command = plan

  assert {
    condition     = aws_dynamodb_table.checkpoints.billing_mode == "PAY_PER_REQUEST"
    error_message = "La tabla de checkpoints debe ir bajo demanda: sin tráfico, 0 €."
  }

  assert {
    condition = (
      aws_dynamodb_table.checkpoints.hash_key == "PK" &&
      aws_dynamodb_table.checkpoints.range_key == "SK"
    )
    error_message = "El saver de langgraph-checkpoint-aws usa las claves PK y SK."
  }

  assert {
    condition = (
      one(aws_dynamodb_table.checkpoints.ttl).enabled &&
      one(aws_dynamodb_table.checkpoints.ttl).attribute_name == "ttl"
    )
    error_message = "Sin TTL en `ttl`, los checkpoints no caducan y la tabla crece sin fin."
  }

  assert {
    condition     = one(aws_dynamodb_table.checkpoints.on_demand_throughput).max_write_request_units == 25
    error_message = "Tope de escrituras por segundo: un bucle se queda en throttling, no en factura."
  }

  assert {
    condition     = length(aws_dynamodb_table.checkpoints.point_in_time_recovery) == 0
    error_message = "Sin PITR: cobra por GB y mes."
  }
}
