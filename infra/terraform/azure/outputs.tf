output "search_endpoint" {
  description = "Valor para AZURE_SEARCH__ENDPOINT (estable; solo responde con search_enabled = true)."
  value       = "https://${local.search_name}.search.windows.net"
}

output "servicebus_namespace" {
  description = "Valor para SERVICE_BUS__FULLY_QUALIFIED_NAMESPACE."
  value       = "${azurerm_servicebus_namespace.main.name}.servicebus.windows.net"
}

output "resource_group" {
  value = azurerm_resource_group.main.name
}

output "storage_resource_id" {
  description = "Valor para AZURE_MANAGED__STORAGE_RESOURCE_ID (identidad gestionada)."
  value       = azurerm_storage_account.docs.id
}

output "storage_account_url" {
  description = "Valor para AZURE_MANAGED__STORAGE_ACCOUNT_URL."
  value       = azurerm_storage_account.docs.primary_blob_endpoint
}

output "mcp_apim_urls" {
  description = "Endpoint MCP de cada servidor publicado en APIM (vacío si apim_enabled = false)."
  value = {
    for name, api in azapi_resource.mcp_server :
    name => "${azurerm_api_management.mcp[0].gateway_url}/genaipocs-${name}/mcp"
  }
}

output "api_center_mcp_registry_url" {
  description = "Endpoint de registro MCP de API Center (6.P1), para VS Code o GitHub Copilot; null sin api_center_enabled."
  value       = var.api_center_enabled ? "https://${azapi_resource.api_center[0].name}.data.${var.location}.azure-apicenter.ms/workspaces/default/v0.1/servers" : null
}

output "content_safety_endpoint" {
  description = "Valor para CONTENT_SAFETY__ENDPOINT (null si content_safety_enabled = false)."
  value       = var.content_safety_enabled ? azurerm_cognitive_account.content_safety[0].endpoint : null
}

output "language_endpoint" {
  description = "Valor para AZURE_LANGUAGE__ENDPOINT (null si language_enabled = false)."
  value       = var.language_enabled ? azurerm_cognitive_account.language[0].endpoint : null
}

output "document_intelligence_endpoint" {
  description = "Valor para DOCUMENTS__AZURE_ENDPOINT (null si document_parsing_enabled = false)."
  value       = var.document_parsing_enabled ? azurerm_cognitive_account.document_intelligence[0].endpoint : null
}

output "document_events" {
  description = "DOCUMENTS__BLOB_ACCOUNT_URL y __BLOB_CONTAINER del contenedor que avisa al indexer (null si document_events_enabled = false)."
  value = var.document_events_enabled ? {
    account_url = azurerm_storage_account.docs.primary_blob_endpoint
    container   = azurerm_storage_container.documents[0].name
  } : null
}

output "event_log" {
  description = "KAFKA__BOOTSTRAP_SERVERS del namespace de Event Hubs (null si event_log_enabled = false)."
  value = var.event_log_enabled ? {
    bootstrap_servers = "${azurerm_eventhub_namespace.log[0].name}.servicebus.windows.net:9093"
    topics            = sort(keys(azurerm_eventhub.log))
  } : null
}

output "vector_db" {
  description = "POSTGRES__* de Flexible Server con Entra ID (POSTGRES__AUTH=azure, POSTGRES__SSL=require, POSTGRES__VECTOR_INDEX=diskann) (null si vector_db_enabled = false)."
  value = var.vector_db_enabled ? {
    host     = azurerm_postgresql_flexible_server.vector_db[0].fqdn
    database = azurerm_postgresql_flexible_server_database.genaipocs[0].name
    user     = var.vector_db_admin_principal_name
  } : null
}

output "cosmos" {
  description = "COSMOS__* de la cuenta con Entra ID (COSMOS__EMULATOR=false) (null si cosmos_enabled = false)."
  value = var.cosmos_enabled ? {
    endpoint  = azurerm_cosmosdb_account.knowledge[0].endpoint
    database  = azurerm_cosmosdb_sql_database.genaipocs[0].name
    container = azapi_resource.cosmos_container[0].name
  } : null
}

output "appinsights_connection_string" {
  description = "Valor para APPLICATIONINSIGHTS_CONNECTION_STRING del collector (null si observability_enabled = false). Con ingesta solo por Entra ID, no da permiso de escritura por sí sola."
  value       = var.observability_enabled ? azurerm_application_insights.main[0].connection_string : null
  sensitive   = true
}

# ---------- Fase 2: Azure AI Foundry (null si foundry_enabled = false) ----------

output "azure_openai_endpoint" {
  description = "Valor para AZURE_OPENAI__ENDPOINT (inferencia con Entra ID)."
  value       = var.foundry_enabled ? "https://${local.foundry_subdomain}.openai.azure.com/" : null
}

output "foundry_project_endpoint" {
  description = "Valor para FOUNDRY_IQ__PROJECT_ENDPOINT (agentes y knowledge bases)."
  value       = var.foundry_enabled ? "https://${local.foundry_subdomain}.services.ai.azure.com/api/projects/${azurerm_cognitive_account_project.main[0].name}" : null
}

output "foundry_project_resource_id" {
  description = "Valor para FOUNDRY_IQ__PROJECT_RESOURCE_ID."
  value       = var.foundry_enabled ? azurerm_cognitive_account_project.main[0].id : null
}

output "foundry_deployments" {
  description = "Nombres para AZURE_OPENAI__CHAT_DEPLOYMENT, __CHEAP_CHAT_DEPLOYMENT y __EMBEDDING_DEPLOYMENT."
  value       = { for k, m in var.foundry_models : k => m.name }
}

output "foundry_memory_store" {
  description = "FOUNDRY_MEMORY__STORE (pasada 7.P); null sin foundry_memory_enabled. El almacén lo crea scripts/provision_foundry_memory.py."
  value       = var.foundry_memory_enabled ? var.foundry_memory_store : null
}

output "model_router_deployment" {
  description = "AZURE_OPENAI__ROUTER_DEPLOYMENT (pasada 2.P); null si el router no está desplegado."
  value       = var.foundry_enabled && var.model_router_enabled ? var.model_router.name : null
}

output "case_review" {
  description = "Pasada 9.P3: Function App de la espera, URL de decisión (con clave de función), colas y plazo."
  value = var.case_review_enabled ? {
    function_app       = azurerm_function_app_flex_consumption.review[0].name
    decide_url         = "https://${azurerm_function_app_flex_consumption.review[0].default_hostname}/api/reviews/{case_id}"
    identity_client_id = azurerm_user_assigned_identity.review[0].client_id
    storage_account    = azurerm_storage_account.review[0].name
    task_hub           = local.review_task_hub
    queues             = { for key, queue in azurerm_servicebus_queue.case_review : key => queue.name }
    sla_seconds        = var.review_sla_seconds
  } : null
}

output "azureml_mlflow_tracking_uri" {
  description = "Valor para LLMOPS__AZUREML_MLFLOW_URI: URI azureml:// del workspace (el adaptador la pasa a la REST v2.0)."
  value = var.llmops_enabled ? format(
    "azureml://%s.api.azureml.ms/mlflow/v1.0%s",
    azurerm_machine_learning_workspace.llmops[0].location,
    azurerm_machine_learning_workspace.llmops[0].id,
  ) : null
}

output "app_config_endpoint" {
  description = "14 A.11: valor para APP_CONFIG__ENDPOINT (null si app_config_enabled = false)."
  value       = var.app_config_enabled ? azurerm_app_configuration.main[0].endpoint : null
}

output "key_vault_uri" {
  description = "14 A.11: Key Vault de los secretos que no pueden ser Entra ID (null si app_config_enabled = false)."
  value       = var.app_config_enabled ? azurerm_key_vault.main[0].vault_uri : null
}

output "app_config_keys" {
  description = "14 A.11: claves que publica Terraform (solo los nombres)."
  value       = sort(concat(keys(local.app_config_keys), keys(var.app_config_enabled ? var.app_config_secret_refs : {})))
}

# ---------- 14 B.5: servicios en Container Apps (null si container_apps_enabled = false) ----------

output "container_apps" {
  description = "URL HTTPS de cada servicio en Container Apps (los workers de colas no tienen)."
  value = var.container_apps_enabled ? {
    for name, app in azurerm_container_app.service : name => "https://${app.ingress[0].fqdn}"
    if length(local.container_apps[name].queues) == 0
  } : null
}

# ---------- 14 B.8b: gateway MCP (null si mcp_apps_enabled = false) ----------

output "mcp_gateway_url" {
  description = "Endpoint MCP del gateway (MCP__GATEWAY_URL)."
  value       = var.container_apps_enabled && var.mcp_apps_enabled ? "https://${azurerm_container_app.service["mcp_gateway"].ingress[0].fqdn}/mcp" : null
}

output "a2a_identity_principal_id" {
  description = "Object ID de la identidad del orquestador: a2a_orchestrator_principal_id del módulo azure-identity."
  value       = one(azurerm_user_assigned_identity.orchestrator[*].principal_id)
  sensitive   = true
}

output "mcp_gateway_identity_principal_id" {
  description = "Object ID de la identidad del gateway: gateway_federated_principal_id del módulo azure-identity."
  value       = one(azurerm_user_assigned_identity.mcp_gateway[*].principal_id)
  sensitive   = true
}
