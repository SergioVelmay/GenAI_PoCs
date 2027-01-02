# Fase 15.5: GitHub Actions entra en GCP sin claves (Workload Identity Federation) con dos cuentas.
#
#   AWS (aws-bootstrap)                       GCP
#   proveedor OIDC de IAM                     pool + proveedor de identidades
#   rol con AssumeRoleWithWebIdentity         cuenta de servicio que el pool puede suplantar
#   condición sobre `sub`                     condición del proveedor + principal://.../subject/<sub>
#
#   plan    solo la rama main                 lectura del proyecto y del estado
#   apply   solo el environment gcp-apply     administra los servicios que despliega la capa base
#           (aprobación de Sergio, main)      (sin owner, editor ni administración de IAM)
#
# Va aparte de infra/terraform/gcp por el mismo motivo que aws-bootstrap: la identidad de la CI no
# puede depender del estado que esa misma CI planifica. Lo aplica Sergio. IAM no cobra.
#
# Lo que la cuenta de apply NO puede hacer, a propósito: crear o modificar cuentas de servicio,
# conceder roles en el proyecto y editar roles propios. Con cualquiera de las tres podría darse
# más permisos, y las condiciones de IAM no sirven para acotarlo: las cuentas de servicio no
# exponen `resource.name`, así que no se puede excluir una concreta. Esos cambios se aplican en local.

locals {
  name              = "${var.project}-${var.environment}"
  state_bucket      = "${var.project_id}-tfstate"
  github_repo_parts = split("/", var.github_repository)

  # El repo usa el `sub` inmutable de GitHub, con los IDs numéricos (como en aws-bootstrap).
  github_sub_prefix = "repo:${local.github_repo_parts[0]}@${var.github_owner_id}/${local.github_repo_parts[1]}@${var.github_repository_id}"
  subjects = {
    plan  = "${local.github_sub_prefix}:ref:refs/heads/main"
    apply = "${local.github_sub_prefix}:environment:${var.github_apply_environment}"
  }

  read_roles = [
    "roles/viewer",
    "roles/iam.securityReviewer",              # getIamPolicy de cada recurso
    "roles/serviceusage.serviceUsageConsumer", # proyecto de cuota (user_project_override)
  ]

  # Un rol por servicio de la capa base. Lo efímero (Cloud SQL, GKE, AlloyDB...) se aplica en local.
  apply_roles = [
    "roles/aiplatform.admin", # configuración de RAG Engine
    "roles/artifactregistry.admin",
    "roles/cloudfunctions.admin",
    "roles/cloudscheduler.admin",
    "roles/datastore.owner", # base e índices de Firestore
    "roles/logging.configWriter",
    "roles/monitoring.editor",
    "roles/pubsub.admin",
    "roles/run.admin",
    "roles/serviceusage.serviceUsageAdmin",
  ]

  project_roles = merge(
    { for role in local.read_roles : "plan ${role}" => { account = "plan", role = role } },
    { for role in concat(local.read_roles, local.apply_roles) : "apply ${role}" => { account = "apply", role = role } },
  )
}

# ---------- Cuentas ----------

resource "google_service_account" "ci" {
  for_each = {
    # La cuenta de la 0.G: se importa, no se crea (docs/fase-15-gcp.md, 15.5).
    plan  = { id = "${local.name}-ci", what = "plan, solo lectura" }
    apply = { id = "${local.name}-ci-apply", what = "apply aprobado" }
  }

  account_id   = each.value.id
  display_name = "Genaipocs ${var.environment}: CI de GitHub Actions (${each.value.what})"
  description  = "infra/terraform/gcp desde GitHub Actions (15.5). Sin claves: Workload Identity Federation."
}

# ---------- Federación ----------

# Ojo: un pool borrado queda 30 días en papelera y su ID no se puede reutilizar mientras tanto.
resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "${local.name}-github"
  display_name              = "GitHub Actions"
  description               = "Tokens OIDC de GitHub Actions de ${var.github_repository}"

  lifecycle {
    prevent_destroy = true
  }
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github-actions"
  display_name                       = "GitHub Actions"

  attribute_mapping = {
    "google.subject"                = "assertion.sub"
    "attribute.repository"          = "assertion.repository"
    "attribute.repository_id"       = "assertion.repository_id"
    "attribute.repository_owner_id" = "assertion.repository_owner_id"
    "attribute.ref"                 = "assertion.ref"
    "attribute.workflow_ref"        = "assertion.job_workflow_ref"
  }

  # Primera puerta: IDs numéricos (inmutables) y solo main. Una PR, un fork u otra rama no obtienen
  # ni el token federado, aunque modifiquen el workflow.
  attribute_condition = join(" && ", [
    "assertion.repository_owner_id == '${var.github_owner_id}'",
    "assertion.repository_id == '${var.github_repository_id}'",
    "assertion.ref in ['refs/heads/main']",
  ])

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }

  lifecycle {
    prevent_destroy = true
  }
}

# Segunda puerta: cada cuenta solo acepta su `sub`. El job de plan no puede suplantar a la de apply.
resource "google_service_account_iam_member" "ci_federation" {
  for_each = local.subjects

  service_account_id = google_service_account.ci[each.key].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principal://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/subject/${each.value}"
}

# ---------- Permisos ----------

resource "google_project_iam_member" "ci" {
  for_each = local.project_roles

  project = var.project_id
  role    = each.value.role
  member  = google_service_account.ci[each.value.account].member
}

# Buckets de la aplicación, menos el del estado: la CI no puede cambiar su versionado ni su acceso.
resource "google_project_iam_member" "ci_apply_buckets" {
  project = var.project_id
  role    = "roles/storage.admin"
  member  = google_service_account.ci["apply"].member

  condition {
    title       = "menos-el-estado"
    description = "Todos los buckets salvo el del estado de Terraform."
    expression  = "!resource.name.startsWith('projects/_/buckets/${local.state_bucket}')"
  }
}

# El estado: leer (plan) o leer y escribir (apply), solo el de infra/terraform/gcp. El backend
# lista el bucket para buscar workspaces; por eso la condición deja pasar el propio bucket.
resource "google_storage_bucket_iam_member" "ci_state" {
  for_each = {
    plan  = "roles/storage.objectViewer"
    apply = "roles/storage.objectUser"
  }

  bucket = local.state_bucket
  role   = each.value
  member = google_service_account.ci[each.key].member

  condition {
    title       = "estado-de-gcp"
    description = "Solo ${var.state_prefix}/, no el estado de gcp-bootstrap."
    expression  = "resource.type == 'storage.googleapis.com/Bucket' || resource.name.startsWith('projects/_/buckets/${local.state_bucket}/objects/${var.state_prefix}/')"
  }
}

# Desplegar un servicio con una cuenta exige poder actuar como ella. Cuenta a cuenta y no en el
# proyecto: la de App Engine, que Google crea con `editor`, queda fuera.
resource "google_service_account_iam_member" "ci_act_as" {
  for_each = var.act_as_accounts

  service_account_id = "projects/${var.project_id}/serviceAccounts/${each.value}@${var.project_id}.iam.gserviceaccount.com"
  role               = "roles/iam.serviceAccountUser"
  member             = google_service_account.ci["apply"].member
}

# Presupuestos: son de la cuenta de facturación, no del proyecto.
resource "google_billing_account_iam_member" "ci" {
  for_each = {
    plan  = "roles/billing.viewer"
    apply = "roles/billing.costsManager"
  }

  billing_account_id = var.billing_account
  role               = each.value
  member             = google_service_account.ci[each.key].member
}
