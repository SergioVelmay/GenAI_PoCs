# Fase 13.4: estado de LangGraph del orquestador en DynamoDB (`langgraph-checkpoint-aws`), el
# equivalente gestionado de AsyncPostgresSaver (orchestrator/checkpoints.py). Capa base: bajo
# demanda, sin capacidad reservada, así que sin tráfico cuesta 0 € (25 GB de almacenamiento entran
# en la capa gratuita permanente). Equivale a Cosmos DB serverless en Azure y a Firestore en GCP.
#
# Esquema del saver: PK/SK de texto (CHECKPOINT_<thread>, CHUNK_..., WRITES_...) y caducidad en
# `ttl` (DYNAMODB__TTL_SECONDS, 7 días): DynamoDB borra lo caducado sin consumir escrituras, así
# la tabla no crece. Sin descarga a S3: el estado del orquestador está muy por debajo de 350 KB.

resource "aws_dynamodb_table" "checkpoints" {
  name         = "${local.name}-checkpoints"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "PK"
  range_key    = "SK"

  attribute {
    name = "PK"
    type = "S"
  }

  attribute {
    name = "SK"
    type = "S"
  }

  ttl {
    attribute_name = "ttl"
    enabled        = true
  }

  # Tope de unidades por segundo: un bucle descontrolado se queda en throttling, no en factura.
  on_demand_throughput {
    max_read_request_units  = 25
    max_write_request_units = 25
  }

  # Cifrado con la clave propiedad de AWS (sin coste); sin PITR, que cobra por GB y mes.
  server_side_encryption {
    enabled = false
  }
}
