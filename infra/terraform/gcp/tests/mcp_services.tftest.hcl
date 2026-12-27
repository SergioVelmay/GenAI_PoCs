# Fase 15.4: plan simulado (sin credenciales, sin red, sin coste) de los servidores MCP y el gateway
# en Cloud Run: apagados por defecto, privados con IAM, sin estado, cada uno con su puerto, y el
# reparto de permisos (la aplicación solo invoca al gateway; el gateway, a los servidores).

mock_provider "google" {
  mock_data "google_project" {
    defaults = {
      number = "123456789012"
    }
  }

  mock_resource "google_service_account" {
    defaults = {
      email  = "genaipocs-dev-test@genaipocs-test.iam.gserviceaccount.com"
      member = "serviceAccount:genaipocs-dev-test@genaipocs-test.iam.gserviceaccount.com"
      name   = "projects/genaipocs-test/serviceAccounts/genaipocs-dev-test@genaipocs-test.iam.gserviceaccount.com"
      id     = "projects/genaipocs-test/serviceAccounts/genaipocs-dev-test@genaipocs-test.iam.gserviceaccount.com"
    }
  }
}

mock_provider "google-beta" {}

override_resource {
  target = google_service_account.app
  # Conocidos ya en el plan: así se comprueba quién invoca a quién sin aplicar.
  override_during = plan
  values = {
    email  = "app@genaipocs-test.iam.gserviceaccount.com"
    member = "serviceAccount:app@genaipocs-test.iam.gserviceaccount.com"
    name   = "projects/genaipocs-test/serviceAccounts/app@genaipocs-test.iam.gserviceaccount.com"
  }
}

override_resource {
  target = google_service_account.mcp_gateway
  # Conocidos ya en el plan: así se comprueba quién invoca a quién sin aplicar.
  override_during = plan
  values = {
    email  = "gw@genaipocs-test.iam.gserviceaccount.com"
    member = "serviceAccount:gw@genaipocs-test.iam.gserviceaccount.com"
    name   = "projects/genaipocs-test/serviceAccounts/gw@genaipocs-test.iam.gserviceaccount.com"
  }
}

override_resource {
  target = google_service_account.mcp_servers["catalog"]
  # Conocidos ya en el plan: así se comprueba quién invoca a quién sin aplicar.
  override_during = plan
  values = {
    email  = "catalog@genaipocs-test.iam.gserviceaccount.com"
    member = "serviceAccount:catalog@genaipocs-test.iam.gserviceaccount.com"
    name   = "projects/genaipocs-test/serviceAccounts/catalog@genaipocs-test.iam.gserviceaccount.com"
  }
}

override_resource {
  target = google_service_account.mcp_servers["ticketing"]
  # Conocidos ya en el plan: así se comprueba quién invoca a quién sin aplicar.
  override_during = plan
  values = {
    email  = "ticketing@genaipocs-test.iam.gserviceaccount.com"
    member = "serviceAccount:ticketing@genaipocs-test.iam.gserviceaccount.com"
    name   = "projects/genaipocs-test/serviceAccounts/ticketing@genaipocs-test.iam.gserviceaccount.com"
  }
}

override_resource {
  target = google_service_account.mcp_servers["refunds"]
  # Conocidos ya en el plan: así se comprueba quién invoca a quién sin aplicar.
  override_during = plan
  values = {
    email  = "refunds@genaipocs-test.iam.gserviceaccount.com"
    member = "serviceAccount:refunds@genaipocs-test.iam.gserviceaccount.com"
    name   = "projects/genaipocs-test/serviceAccounts/refunds@genaipocs-test.iam.gserviceaccount.com"
  }
}

# Todo explícito: `terraform test` también carga el terraform.tfvars local.
variables {
  project_id                = "genaipocs-test"
  billing_account           = "000000-000000-000000"
  budget_email              = "alertas@genaipocs.example"
  retrieval_enabled         = false
  edge_enabled              = false
  observability_enabled     = false
  identity_platform_enabled = false
  mcp_services_enabled      = true
  mcp_image                 = "ghcr.io/sergiovelmay/genaipocs-mcp-servers@sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  ticketing_api_url         = ""
}

run "off_by_default" {
  command = plan

  variables {
    mcp_services_enabled = false
  }

  assert {
    condition     = length(google_cloud_run_v2_service.mcp) == 0 && length(google_service_account.mcp_servers) == 0 && output.mcp_services == null
    error_message = "Los servidores MCP deben estar apagados por defecto."
  }
}

run "image_must_be_pinned_by_digest" {
  command = plan

  variables {
    mcp_image = "ghcr.io/sergiovelmay/genaipocs-mcp-servers:gcp-latest"
  }

  expect_failures = [var.mcp_image]
}

run "four_private_services_that_scale_to_zero" {
  command = plan

  assert {
    condition     = toset(keys(google_cloud_run_v2_service.mcp)) == toset(["gateway", "catalog", "ticketing", "refunds"])
    error_message = "Un servicio por servidor MCP y otro para el gateway."
  }

  assert {
    condition     = alltrue([for s in google_cloud_run_v2_service.mcp : !s.invoker_iam_disabled && s.template[0].scaling[0].min_instance_count == 0])
    error_message = "Privados con IAM y a cero en reposo."
  }

  assert {
    condition = alltrue([
      for k, port in { gateway = 8100, catalog = 8101, ticketing = 8102, refunds = 8103 } :
      google_cloud_run_v2_service.mcp[k].template[0].containers[0].ports[0].container_port == port
      && google_cloud_run_v2_service.mcp[k].template[0].containers[0].startup_probe[0].http_get[0].port == port
      && tolist(google_cloud_run_v2_service.mcp[k].template[0].containers[0].args) == tolist([k])
    ])
    error_message = "El argumento elige el servidor, que escucha en su puerto por defecto."
  }

  assert {
    condition = alltrue([
      for s in google_cloud_run_v2_service.mcp :
      contains([for e in s.template[0].containers[0].env : "${e.name}=${e.value}"], "FASTMCP_STATELESS_HTTP=true")
      && contains([for e in s.template[0].containers[0].env : "${e.name}=${e.value}"], "MCP__AUTH=jwt")
    ])
    error_message = "Sin sesiones en memoria y siempre con JWT."
  }

  # Lo que falló en el primer apply (27-12-2026): sin proyecto, los logs en formato gcp no arrancan.
  assert {
    condition = alltrue([
      for s in google_cloud_run_v2_service.mcp :
      contains([for e in s.template[0].containers[0].env : e.name], "GCP__PROJECT")
    ])
    error_message = "Los cuatro servicios necesitan GCP__PROJECT."
  }

  assert {
    condition     = alltrue([for s in google_cloud_run_v2_service.mcp : s.template[0].scaling[0].max_instance_count == 1])
    error_message = "Una instancia por servicio MCP, aunque edge y retrieval admitan más."
  }
}

run "only_the_gateway_invokes_the_servers" {
  command = plan

  assert {
    condition     = length(google_cloud_run_v2_service_iam_member.mcp_server_invoker) == 3 && alltrue([for m in google_cloud_run_v2_service_iam_member.mcp_server_invoker : m.member == "serviceAccount:gw@genaipocs-test.iam.gserviceaccount.com" && m.role == "roles/run.invoker"])
    error_message = "A los servidores solo los invoca la cuenta del gateway."
  }

  assert {
    condition     = google_cloud_run_v2_service_iam_member.mcp_gateway_invoker[0].member == "serviceAccount:app@genaipocs-test.iam.gserviceaccount.com"
    error_message = "La aplicación solo invoca al gateway."
  }

  assert {
    condition     = google_cloud_run_v2_service.mcp["gateway"].template[0].service_account == "gw@genaipocs-test.iam.gserviceaccount.com" && alltrue([for k in ["catalog", "ticketing", "refunds"] : google_cloud_run_v2_service.mcp[k].template[0].service_account == "${k}@genaipocs-test.iam.gserviceaccount.com"])
    error_message = "El gateway firma con su cuenta; cada servidor tiene la suya, sin permisos de aplicación."
  }
}

run "gateway_and_servers_agree_on_the_token" {
  command = plan

  assert {
    condition     = ({ for e in google_cloud_run_v2_service.mcp["gateway"].template[0].containers[0].env : e.name => e.value })["MCP__SIGNER_SERVICE_ACCOUNT"] == ({ for e in google_cloud_run_v2_service.mcp["refunds"].template[0].containers[0].env : e.name => e.value })["MCP__ISSUER"]
    error_message = "El emisor que validan los servidores es la cuenta que firma en el gateway."
  }

  assert {
    condition     = jsondecode(({ for e in google_cloud_run_v2_service.mcp["gateway"].template[0].containers[0].env : e.name => e.value })["MCP__SERVERS"]) == { for s in ["catalog", "ticketing", "refunds"] : s => "https://genaipocs-dev-mcp-${s}-123456789012.europe-west4.run.app/mcp" }
    error_message = "El gateway conoce la URL determinista de los tres servidores."
  }

  assert {
    condition     = ({ for e in google_cloud_run_v2_service.mcp["gateway"].template[0].containers[0].env : e.name => e.value })["MCP__GATEWAY_AUTH__ISSUER"] == "https://accounts.google.com" && ({ for e in google_cloud_run_v2_service.mcp["gateway"].template[0].containers[0].env : e.name => e.value })["MCP__GATEWAY_AUTH__AUDIENCE"] == "api://genaipocs-mcp/gateway"
    error_message = "Sin Identity Platform, el gateway acepta ID tokens de Google con su audience."
  }

  assert {
    condition     = !contains(keys({ for e in google_cloud_run_v2_service.mcp["catalog"].template[0].containers[0].env : e.name => e.value }), "TICKETING_API__BASE_URL")
    error_message = "Sin ticketing_api_url no se inventa una dirección."
  }
}

run "customers_sign_in_with_identity_platform" {
  command = plan

  variables {
    identity_platform_enabled = true
    ticketing_api_url         = "https://ticketing.example"
  }

  assert {
    condition     = ({ for e in google_cloud_run_v2_service.mcp["gateway"].template[0].containers[0].env : e.name => e.value })["MCP__GATEWAY_AUTH__ISSUER"] == "https://securetoken.google.com/genaipocs-test" && ({ for e in google_cloud_run_v2_service.mcp["gateway"].template[0].containers[0].env : e.name => e.value })["MCP__GATEWAY_AUTH__CUSTOMER_CLAIM"] == "customer_id"
    error_message = "Con Identity Platform, el cliente sale de su claim customer_id."
  }

  assert {
    condition     = ({ for e in google_cloud_run_v2_service.mcp["ticketing"].template[0].containers[0].env : e.name => e.value })["TICKETING_API__BASE_URL"] == "https://ticketing.example"
    error_message = "Las tools llaman a la ticketing_api indicada."
  }
}

run "telemetry_only_with_observability" {
  command = plan

  variables {
    observability_enabled = true
  }

  assert {
    condition     = alltrue([for s in google_cloud_run_v2_service.mcp : length(s.template[0].containers) == 2]) && length(google_project_iam_member.mcp_telemetry_writer) == 4 && length(google_project_iam_member.mcp_metric_writer) == 4
    error_message = "Collector como sidecar y permiso de telemetría para las cuatro cuentas."
  }

  # La línea la escribe `genaipocs_mcp/availability.py`: si cambia allí, la alerta se queda muda.
  assert {
    condition     = strcontains(google_logging_metric.mcp_server_unavailable[0].filter, "jsonPayload.message:\"mcp_server_unavailable server=\"") && strcontains(google_logging_metric.mcp_server_unavailable[0].filter, "-mcp-gateway\"") && toset(keys(google_logging_metric.mcp_server_unavailable[0].label_extractors)) == toset(["server", "error"])
    error_message = "Métrica sobre la línea de servidor caído del gateway, por servidor y error."
  }

  assert {
    condition     = google_monitoring_alert_policy.mcp_server_unavailable[0].conditions[0].condition_threshold[0].threshold_value == 4 && length(google_monitoring_alert_policy.mcp_server_unavailable[0].conditions[0].condition_threshold[0].aggregations[0].group_by_fields) == 2
    error_message = "Una sola llamada fallida (hasta dos líneas) no debe avisar."
  }
}
