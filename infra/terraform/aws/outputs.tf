output "sqs_queue_url" {
  value = aws_sqs_queue.knowledge.url
}

output "sqs_dlq_url" {
  value = aws_sqs_queue.knowledge_dlq.url
}

output "vector_bucket_name" {
  description = "Valor para S3_VECTORS__BUCKET_NAME."
  value       = aws_s3vectors_vector_bucket.knowledge.vector_bucket_name
}

output "vector_index_arn" {
  value = aws_s3vectors_index.knowledge.index_arn
}

output "indexer_worker_policy_arn" {
  value = aws_iam_policy.indexer_worker.arn
}

output "account_id" {
  value = data.aws_caller_identity.current.account_id
}

output "budgets" {
  description = "Presupuesto mensual en bruto (13.1): nombre y tope en USD. Lo lee el barrido (13.3)."
  value       = { for key, budget in aws_budgets_budget.this : key => { name = budget.name, limit_usd = budget.limit_amount } }
}

output "mcp_gateway_url" {
  description = "Valor para MCP__GATEWAY_URL (vacío si el gateway está desactivado)."
  value       = one(aws_bedrockagentcore_gateway.mcp[*].gateway_url)
}

output "agent_registry_id" {
  description = "Registro MCP (6.P1): --registry-id de python -m genaipocs_mcp.registry."
  value       = one(aws_agentregistry_registry.mcp[*].registry_id)
}

output "bedrock_evals_bucket" {
  description = "Valor para BEDROCK_EVAL__BUCKET (vacío si Bedrock Evaluations está desactivado)."
  value       = one(aws_s3_bucket.evals[*].bucket)
}

output "bedrock_evals_role_arn" {
  description = "Valor para BEDROCK_EVAL__ROLE_ARN: rol que asume el job de evaluación."
  value       = one(aws_iam_role.bedrock_evals[*].arn)
}

output "sagemaker_mlflow_app_arn" {
  description = "Valor para LLMOPS__SAGEMAKER_MLFLOW_ARN (vacío si llmops_enabled = false)."
  value       = one(aws_sagemaker_mlflow_app.llmops[*].arn)
}

output "online_eval" {
  description = "Evaluación online gestionada (12.P5): configuración, evaluadores y grupo de logs de los resultados."
  value = local.online_eval == 1 ? {
    config_id  = aws_bedrockagentcore_online_evaluation_config.booking[0].online_evaluation_config_id
    evaluators = local.online_eval_spec.evaluators
    results    = aws_bedrockagentcore_online_evaluation_config.booking[0].output_config
  } : null
}

output "llmops_policy_arn" {
  description = "Política para quien publica prompts y registra A/B: adjuntarla a la identidad de BEDROCK__PROFILE."
  value       = one(aws_iam_policy.llmops[*].arn)
}

output "agentcore_memory_id" {
  description = "Valor para AGENTCORE__MEMORY_ID (vacío si AgentCore está desactivado)."
  value       = one(aws_bedrockagentcore_memory.booking[*].id)
}

output "agentcore_runtime_arn" {
  description = "Valor para AGENTCORE__RUNTIME_ARN (vacío sin imagen)."
  value       = one(aws_bedrockagentcore_agent_runtime.booking[*].agent_runtime_arn)
}

output "agentcore_harness_arn" {
  description = "Valor para AGENTCORE__HARNESS_ARN (pasada 7.P4); null si el harness está desactivado."
  value       = one(aws_bedrockagentcore_harness.booking[*].arn)
}

output "agentcore_harness_invoke_policy_arn" {
  description = "Política para el rol del backend que invoca el harness (fase 13)."
  value       = one(aws_iam_policy.agentcore_harness_invoke[*].arn)
}

output "kb_docs_bucket" {
  description = "Valor para BEDROCK_KB__DOCS_BUCKET."
  value       = aws_s3_bucket.docs.bucket
}

output "knowledge_base_id" {
  description = "Valor para BEDROCK_KB__KNOWLEDGE_BASE_ID."
  value       = aws_bedrockagent_knowledge_base.main.id
}

output "kb_data_source_id" {
  description = "Valor para BEDROCK_KB__DATA_SOURCE_ID."
  value       = aws_bedrockagent_data_source.docs.data_source_id
}

output "observability" {
  description = "Grupos de logs y política del collector ADOT (null si observability_enabled = false)."
  value = var.observability_enabled ? {
    app_log_group         = aws_cloudwatch_log_group.app[0].name
    metrics_log_group     = aws_cloudwatch_log_group.metrics[0].name
    collector_policy_arn  = aws_iam_policy.otel_collector[0].arn
    alerts_topic_arn      = aws_sns_topic.alerts[0].arn
    cloudwatch_metrics_ns = local.metrics_ns
  } : null
}

output "document_parsing" {
  description = "DOCUMENTS__BDA_PROJECT_ARN, __BDA_PROFILE_ARN y __AWS_REGION, y la política para el indexer (null si document_parsing_enabled = false)."
  value = var.document_parsing_enabled ? {
    project_arn = aws_bedrockdataautomation_project.documents[0].arn
    profile_arn = local.bda_profile_arn
    region      = var.region
    policy_arn  = aws_iam_policy.document_parsing[0].arn
  } : null
}

output "document_events" {
  description = "DOCUMENTS__S3_BUCKET y regla de EventBridge que avisa a la cola del indexer (null si document_events_enabled = false)."
  value = var.document_events_enabled ? {
    bucket = aws_s3_bucket.documents[0].bucket
    rule   = aws_cloudwatch_event_rule.document_published[0].name
  } : null
}

output "event_log" {
  description = "KAFKA__BOOTSTRAP_SERVERS (IAM, 9098) y políticas del worker y de quien crea los temas (null si event_log_enabled = false)."
  value = var.event_log_enabled ? {
    bootstrap_servers = aws_msk_serverless_cluster.log[0].bootstrap_brokers_sasl_iam
    cluster_arn       = aws_msk_serverless_cluster.log[0].arn
    client_policy_arn = aws_iam_policy.event_log_client[0].arn
    admin_policy_arn  = aws_iam_policy.event_log_admin[0].arn
  } : null
}

output "vector_db" {
  description = "POSTGRES__* de Aurora con IAM (POSTGRES__AUTH=aws, POSTGRES__SSL=require) y política rds-db:connect (null si vector_db_enabled = false)."
  value = var.vector_db_enabled ? {
    host = var.vector_db_express ? aws_cloudformation_stack.vector_db_express[0].outputs["Host"] : aws_rds_cluster.vector_db[0].endpoint
    port = var.vector_db_express ? tonumber(aws_cloudformation_stack.vector_db_express[0].outputs["Port"]) : aws_rds_cluster.vector_db[0].port
    # Exprés: la base de datos no la crea la pila, sino el alta del usuario de la aplicación.
    database           = "genaipocs"
    user               = var.vector_db_user
    connect_policy_arn = aws_iam_policy.vector_db_connect[0].arn
    # Exprés: sin secreto, el usuario maestro (`postgres`) también entra con IAM.
    master_secret_arn = var.vector_db_express ? null : aws_rds_cluster.vector_db[0].master_user_secret[0].secret_arn
  } : null
}

output "comprehend_pii" {
  description = "COMPREHEND__REGION y roles con el permiso (null si comprehend_pii_enabled = false)."
  value = var.comprehend_pii_enabled ? {
    region = var.region
    roles  = sort(keys(local.comprehend_pii_roles))
  } : null
}

output "bedrock_guardrail" {
  description = "BEDROCK_GUARDRAIL__GUARDRAIL_ID y __VERSION (null si está desactivado)."
  value = var.bedrock_guardrail_enabled ? {
    guardrail_id = aws_bedrock_guardrail.harness[0].guardrail_id
    version      = aws_bedrock_guardrail_version.harness[0].version
  } : null
}

output "case_review" {
  description = "Espera humana con SLA (9.P1): máquina de estados, colas y política para la consola de operaciones."
  value = var.case_review_enabled ? {
    state_machine_arn   = aws_sfn_state_machine.case_review[0].arn
    pipe_name           = aws_pipes_pipe.case_outcomes[0].name
    queues              = { for key, queue in aws_sqs_queue.case_review : key => queue.url }
    reviewer_policy_arn = aws_iam_policy.case_reviewer[0].arn
    sla_seconds         = var.review_sla_seconds
  } : null
}

output "checkpoints_table_name" {
  description = "Valor para DYNAMODB__TABLE_NAME (checkpointer de LangGraph, 13.4)."
  value       = aws_dynamodb_table.checkpoints.name
}

output "services" {
  description = "Servicios en ECS Fargate (13.7): URL del balanceador y datos de Cognito para las pruebas (null si services_enabled = false)."
  value = var.services_enabled ? {
    cluster       = aws_ecs_cluster.services[0].name
    urls          = { for service, config in local.services_public : service => "http://${aws_lb.services[0].dns_name}:${config.listener_port}" }
    user_pool_id  = aws_cognito_user_pool.services[0].id
    app_client_id = aws_cognito_user_pool_client.services[0].id
    # Segunda parte (null si agents_enabled = false).
    mcp_client_id         = local.agents_on ? aws_cognito_user_pool_client.mcp[0].id : null
    orchestrator_role_arn = local.agents_on ? aws_iam_role.orchestrator[0].arn : null
    postgres_users        = values(local.postgres_users)
    # Tercera parte (vacío si queue_workers_enabled = false).
    queues = { for queue, resource in aws_sqs_queue.cases : queue => resource.url }
  } : null
}

output "outbound_identity_issuer" {
  description = "Emisor de los JWT de STS de la cuenta (null si outbound_identity_enabled = false)."
  value       = one(aws_iam_outbound_web_identity_federation.this[*].issuer_identifier)
}
