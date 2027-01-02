# Checkpoint G→13.3: apply REAL del módulo de AWS contra el AWS Emulator oficial (coste 0).
#
#   docker compose --profile aws up -d
#   terraform test -test-directory=tests-emulator      (en infra/terraform/aws)
#
# terraform test guarda el estado en memoria y destruye al terminar: no toca terraform.tfstate.
# Va en un directorio aparte para que el `terraform test` de la CI (tests/, con mock_provider)
# no lo ejecute sin emulador. Cada `run` activa un módulo sobre el mismo estado: al pasar al
# siguiente, Terraform destruye el anterior, así que se prueban la creación y el borrado.
#
# Fuera de este test (huecos del emulador 1.0.569, ver docs/fase-13-g-checkpoint.md):
# - queue_workers: exige los servicios de la 13.7 (ECS, balanceador, Aurora); sus planes, en
#   tests/queue_workers.tftest.hcl, y las colas se probaron contra el emulador en la 13.7.
# - Targets del MCP gateway: el emulador hace el tool discovery contra la URL, como AWS, y aquí
#   no hay servidores MCP en HTTPS públicos (se prueba el gateway sin targets).

variables {
  budget_email = "alertas@genaipocs.example"
  # La misma región que el provider de abajo (13.1: el módulo usa eu-north-1 por defecto). Si no
  # coinciden, las condiciones aws:SourceArn de las confianzas (Step Functions, Pipes) apuntan a
  # otra región y el emulador, que aplica IAM, deniega el AssumeRole.
  region = "eu-west-1"
  # Cambio de toda la cuenta (13.7): el emulador prueba recursos, no la configuración de la cuenta.
  outbound_identity_enabled = false
}

# Sustituye al provider del módulo. Tres redes de seguridad para que nada llegue a AWS:
# 1. Las claves son las del emulador (nuevas en cada arranque): AWS las rechazaría.
# 2. Proxy inexistente salvo para 127.0.0.1: un endpoint olvidado en `endpoints` falla en local
#    en vez de salir a internet (pasó con S3 Control, que el provider usa para las etiquetas de S3).
# 3. El primer `run` comprueba que la cuenta es la del emulador (000000000000).
provider "aws" {
  region            = "eu-west-1"
  access_key        = regex("aws_access_key_id = (\\S+)", file("../../../.aws-emulator/9297/emulator_credentials"))[0]
  secret_key        = regex("aws_secret_access_key = (\\S+)", file("../../../.aws-emulator/9297/emulator_credentials"))[0]
  custom_ca_bundle  = "../../../.aws-emulator/9297/ca.pem"
  s3_use_path_style = true
  http_proxy        = "http://127.0.0.1:9"
  https_proxy       = "http://127.0.0.1:9"
  no_proxy          = "127.0.0.1"
  max_retries       = 2
  # Sin el id de cuenta, el provider lee las etiquetas de los buckets con GetBucketTagging (S3) y
  # no con S3 Control, que antepone la cuenta al host (000000000000.127.0.0.1) y nunca llega al
  # emulador. Por eso no se usa `allowed_account_ids` (necesita el id); lo sustituye el assert.
  # Hacen falta las dos: la validación de credenciales también obtiene el id (sts:GetCallerIdentity).
  skip_requesting_account_id  = true
  skip_credentials_validation = true

  endpoints {
    applicationautoscaling = "https://127.0.0.1:9297"
    bedrock                = "https://127.0.0.1:9297"
    bedrockagent           = "https://127.0.0.1:9297"
    bedrockagentcore       = "https://127.0.0.1:9297"
    bedrockdataautomation  = "https://127.0.0.1:9297"
    budgets                = "https://127.0.0.1:9297"
    cloudwatch             = "https://127.0.0.1:9297"
    dynamodb               = "https://127.0.0.1:9297"
    ec2                    = "https://127.0.0.1:9297"
    ecs                    = "https://127.0.0.1:9297"
    events                 = "https://127.0.0.1:9297"
    iam                    = "https://127.0.0.1:9297"
    logs                   = "https://127.0.0.1:9297"
    pipes                  = "https://127.0.0.1:9297"
    rds                    = "https://127.0.0.1:9297"
    s3                     = "https://127.0.0.1:9297"
    s3control              = "https://127.0.0.1:9297"
    s3vectors              = "https://127.0.0.1:9297"
    secretsmanager         = "https://127.0.0.1:9297"
    sfn                    = "https://127.0.0.1:9297"
    sns                    = "https://127.0.0.1:9297"
    sqs                    = "https://127.0.0.1:9297"
    sts                    = "https://127.0.0.1:9297"
    xray                   = "https://127.0.0.1:9297"
  }
}

run "base" {
  assert {
    condition     = data.aws_caller_identity.current.account_id == "000000000000"
    error_message = "No es la cuenta del emulador: las peticiones podrían estar llegando a AWS."
  }

  assert {
    condition     = aws_sqs_queue.knowledge.name == "knowledge-documents"
    error_message = "La cola de indexación lleva el nombre lógico del topic."
  }
}

# 9.P1: espera humana con SLA. El emulador aplica IAM a la máquina y al Pipe, así que este apply
# también comprueba que los roles se crean antes de usarse (la ejecución se prueba en
# services/orchestrator/tests/test_case_review_sfn_emulator.py).
run "case_review" {
  variables {
    case_review_enabled = true
    review_sla_seconds  = 600
  }

  assert {
    condition     = output.case_review.state_machine_arn == "arn:aws:states:eu-west-1:000000000000:stateMachine:genaipocs-dev-case-review"
    error_message = "La máquina lleva el nombre que fija la confianza de su rol (aws:SourceArn)."
  }

  assert {
    condition     = aws_pipes_pipe.case_outcomes[0].source == aws_sqs_queue.case_review["outcomes"].arn
    error_message = "El Pipe lee de case-outcomes."
  }

  assert {
    condition     = endswith(output.case_review.queues.reviews, "/case-reviews")
    error_message = "El resultado va a la cola que consume el rol review del worker."
  }
}

# 3.P3: proyecto SYNC de Bedrock Data Automation (salida estándar en Markdown) y su política.
run "document_parsing" {
  variables {
    document_parsing_enabled = true
  }

  assert {
    condition     = aws_bedrockdataautomation_project.documents[0].type == "SYNC"
    error_message = "El emulador acepta el proyecto síncrono que usa InvokeDataAutomation."
  }

  assert {
    condition     = startswith(output.document_parsing.project_arn, "arn:aws:bedrock:eu-west-1:000000000000:data-automation-project/")
    error_message = "El ARN del proyecto es el valor de DOCUMENTS__BDA_PROJECT_ARN."
  }
}

# 3.P5: bucket de documentos -> EventBridge -> cola del indexer, con su política de cola.
run "document_events" {
  variables {
    document_events_enabled = true
  }

  assert {
    condition     = aws_s3_bucket_notification.documents[0].eventbridge
    error_message = "El bucket avisa a EventBridge."
  }

  assert {
    condition     = aws_cloudwatch_event_target.document_published[0].arn == aws_sqs_queue.knowledge.arn
    error_message = "La regla entrega en la cola del indexer."
  }

  assert {
    condition     = strcontains(aws_sqs_queue_policy.knowledge[0].policy, aws_cloudwatch_event_rule.document_published[0].arn)
    error_message = "La cola solo admite mensajes de EventBridge desde esta regla."
  }
}

# Antes que AgentCore: el run que sigue a Memory necesitaría `refresh = false` (ListTagsForResource
# de AgentCore Control devuelve 501 en el emulador).
run "bedrock_evals" {
  variables {
    bedrock_evals_enabled = true
  }

  assert {
    condition     = output.bedrock_evals_bucket == "genaipocs-dev-evals-000000000000"
    error_message = "El bucket de evaluaciones lleva el id de cuenta (los nombres de S3 son globales)."
  }

  assert {
    condition     = output.bedrock_evals_role_arn == aws_iam_role.bedrock_evals[0].arn
    error_message = "El rol de servicio del job se publica para BEDROCK_EVAL__ROLE_ARN."
  }

  assert {
    condition     = strcontains(aws_iam_role.bedrock_evals[0].assume_role_policy, "evaluation-job/*")
    error_message = "La confianza se limita a jobs de evaluación de esta cuenta (diputado confundido)."
  }

  assert {
    condition = (
      strcontains(aws_iam_role_policy.bedrock_evals[0].policy, "inference-profile/eu.anthropic.claude-sonnet-4-6")
      && strcontains(aws_iam_role_policy.bedrock_evals[0].policy, "foundation-model/anthropic.claude-sonnet-4-6")
    )
    error_message = "El rol solo invoca el evaluador: su perfil entre regiones y el modelo base."
  }

  assert {
    condition     = aws_s3_bucket_lifecycle_configuration.evals[0].rule[0].expiration[0].days == 30
    error_message = "Datasets y resultados caducan."
  }
}

run "agents_guardrail_observability" {
  variables {
    agentcore_enabled         = true
    agentcore_container_uri   = "000000000000.dkr.ecr.eu-west-1.amazonaws.com/genaipocs-booking-agent:emulator"
    bedrock_guardrail_enabled = true
    observability_enabled     = true
  }

  assert {
    condition     = aws_bedrockagentcore_memory.booking[0].name == "genaipocs_dev_booking"
    error_message = "Memory solo admite [a-zA-Z][a-zA-Z0-9_]*: el nombre sale de local.agentcore_name."
  }

  assert {
    condition     = output.agentcore_runtime_arn != null
    error_message = "Con imagen, el Runtime se crea y publica su ARN."
  }

  assert {
    condition     = aws_bedrock_guardrail_version.harness[0].version == "1"
    error_message = "El harness fija la primera versión publicada del guardrail."
  }

  assert {
    condition     = length(aws_cloudwatch_metric_alarm.llm_cost_runaway) + length(aws_cloudwatch_metric_alarm.outbox_backlog) == 2
    error_message = "Alarma de coste de modelos y de backlog del outbox."
  }
}

run "mcp_gateway_without_targets" {
  # Sin refresh: ListTagsForResource de AgentCore Control (lo llama la lectura de Memory, Runtime
  # y Gateway) devuelve 501 en el emulador. Crear y borrar sí funcionan.
  plan_options {
    refresh = false
  }

  variables {
    mcp_gateway_enabled     = true
    mcp_oidc_discovery_url  = "https://cognito-idp.eu-west-1.amazonaws.com/eu-west-1_EXAMPLE/.well-known/openid-configuration"
    mcp_oauth_client_id     = "genaipocs-gateway"
    mcp_oauth_client_secret = "solo-para-el-emulador"
  }

  # El enum TOKEN_EXCHANGE (On-Behalf-Of) que el provider no documenta: la API lo acepta.
  assert {
    condition     = aws_bedrockagentcore_oauth2_credential_provider.mcp[0].credential_provider_arn != ""
    error_message = "El proveedor OAuth con token exchange debe crearse."
  }

  assert {
    condition     = length(aws_bedrockagentcore_memory.booking) == 0
    error_message = "Al pasar de run, el módulo anterior se destruye (prueba el borrado)."
  }

  # 6.P2: el policy engine se crea antes que el gateway y este lo lleva asociado en LOG_ONLY.
  assert {
    condition     = aws_bedrockagentcore_gateway.mcp[0].policy_engine_configuration[0].arn == aws_bedrockagentcore_policy_engine.mcp[0].policy_engine_arn
    error_message = "El gateway debe llevar el policy engine de Cedar."
  }
}

# 4.P3: Aurora PostgreSQL serverless con IAM para PgRetrieval (crear y borrar el clúster, el grupo
# de parámetros con TLS obligatorio y la política rds-db:connect).
run "vector_db" {
  # Sin refresh: el estado aún tiene AgentCore del run anterior (ListTagsForResource da 501).
  plan_options {
    refresh = false
  }

  variables {
    vector_db_enabled     = true
    vector_db_client_cidr = "203.0.113.7/32"
    # El emulador no conoce la 17.12 (la por defecto, que sí existe en eu-north-1; 13.6).
    vector_db_engine_version = "17.4"
  }

  assert {
    condition     = aws_rds_cluster.vector_db[0].iam_database_authentication_enabled && aws_rds_cluster.vector_db[0].cluster_resource_id != ""
    error_message = "Aurora con autenticación IAM y su resource id (lo usa la política rds-db:connect)."
  }

  assert {
    condition     = output.vector_db.host != "" && output.vector_db.user == "genaipocs_app"
    error_message = "El output da POSTGRES__HOST y POSTGRES__USER."
  }
}
