# Identidades sin secretos.
#
#   Azure                          AWS                              GCP
#   Managed Identity               IAM Role de la tarea             Cuenta de servicio adjunta
#   az login + rol                 aws sso login + perfil           ADC de usuario + impersonation
#   OIDC → federated credential    OIDC → AssumeRoleWithWebIdentity Workload Identity Federation
#
# Ninguna cuenta de servicio tiene claves JSON: en local, la persona se autentica con su usuario
# y *suplanta* la cuenta (token de 1 h, auditado con su nombre); en la CI, GitHub presenta su
# token OIDC y STS lo cambia por uno de la cuenta de servicio.

# ---------- Cuenta de servicio de la aplicación (desarrollo) ----------
# Es la identidad con la que corren los adaptadores de GCP. Cada fase de la pasada le añade
# solo los roles que necesita (Gemini en la 2.G, Pub/Sub en la 3.G...): mínimo privilegio.

resource "google_service_account" "app" {
  account_id   = "${local.name}-app"
  display_name = "Genaipocs ${var.environment}: aplicación"
  description  = "Identidad de los adaptadores de GCP. Sin claves: se suplanta (local) o se adjunta (nube)."

  depends_on = [google_project_service.enabled]
}

# Necesario para usar el proyecto como proyecto de cuota al llamar a las APIs.
resource "google_project_iam_member" "app_service_usage" {
  project = var.project_id
  role    = "roles/serviceusage.serviceUsageConsumer"
  member  = google_service_account.app.member
}

# Fase 2.G1: llamar a Gemini en Agent Platform (equivalente de "Cognitive Services OpenAI User"
# en Azure y de `bedrock:InvokeModel` en AWS). Incluye más permisos de Agent Platform de los que
# usa el chat; se acota con un rol propio si una fase posterior lo justifica.
resource "google_project_iam_member" "app_agent_platform" {
  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = google_service_account.app.member
}

# Fase 4.G1: reranker del carril B con la Ranking API (`discoveryengine.rankingConfigs.rank`),
# equivalente de `bedrock:Rerank`. No hay recurso que crear ni coste fijo: se paga por consulta.
# Es el rol de lectura más acotado que lo incluye; también lee los data stores de Agent Search
# (4.G3), así que no da permisos de escritura.
resource "google_project_iam_member" "app_ranking" {
  project = var.project_id
  role    = "roles/discoveryengine.viewer"
  member  = google_service_account.app.member
}

# Quién puede suplantarla desde local (GCP__IMPERSONATE_SERVICE_ACCOUNT).
resource "google_service_account_iam_member" "app_impersonation" {
  for_each = toset(var.developer_members)

  service_account_id = google_service_account.app.name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = each.value
}

# ---------- Workload Identity Federation para GitHub Actions ----------
# Desde la 15.5 vive en infra/terraform/gcp-bootstrap: la CI no puede gestionar su propia identidad.
# Aquí solo se sueltan del estado, sin destruirlos (un pool borrado bloquea su ID 30 días). Antes de
# aplicar esto, importarlos allí (docs/fase-15-gcp.md, 15.5).

removed {
  from = google_service_account.ci
  lifecycle {
    destroy = false
  }
}

removed {
  from = google_iam_workload_identity_pool.github
  lifecycle {
    destroy = false
  }
}

removed {
  from = google_iam_workload_identity_pool_provider.github
  lifecycle {
    destroy = false
  }
}

# El permiso antiguo valía para todo el repositorio: este sí se destruye. Lo sustituyen dos, uno por
# cuenta y atados a su contexto (main y el environment gcp-apply).
