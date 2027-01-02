# Fase 15.5: plan simulado (sin credenciales, sin red, sin coste) de la identidad de la CI en GCP.
#
#   terraform test   (en infra/terraform/gcp-bootstrap; lo ejecuta la CI)

mock_provider "google" {
  mock_resource "google_iam_workload_identity_pool" {
    override_during = plan
    defaults = {
      name = "projects/0/locations/global/workloadIdentityPools/genaipocs-dev-github"
    }
  }
}

variables {
  project_id      = "proyecto-de-prueba"
  billing_account = "000000-000000-000000"
}

run "only_main_gets_a_token_and_each_account_has_its_subject" {
  command = plan

  assert {
    condition = alltrue([
      strcontains(google_iam_workload_identity_pool_provider.github.attribute_condition, "assertion.ref in ['refs/heads/main']"),
      strcontains(google_iam_workload_identity_pool_provider.github.attribute_condition, "assertion.repository_id == '1405357932'"),
      strcontains(google_iam_workload_identity_pool_provider.github.attribute_condition, "assertion.repository_owner_id == '42042494'"),
    ])
    error_message = "Solo main de este repositorio, por IDs numéricos."
  }

  assert {
    condition     = endswith(google_service_account_iam_member.ci_federation["plan"].member, "/subject/repo:SergioVelmay@42042494/GenAI_PoCs@1405357932:ref:refs/heads/main")
    error_message = "La cuenta de plan, solo desde la rama main."
  }

  assert {
    condition     = endswith(google_service_account_iam_member.ci_federation["apply"].member, "/subject/repo:SergioVelmay@42042494/GenAI_PoCs@1405357932:environment:gcp-apply")
    error_message = "La cuenta de apply, solo desde el environment con aprobación."
  }
}

run "the_ci_cannot_raise_its_own_permissions" {
  command = plan

  assert {
    condition = length(setintersection(
      toset([for m in google_project_iam_member.ci : m.role]),
      toset([
        "roles/owner",
        "roles/editor",
        "roles/resourcemanager.projectIamAdmin",
        "roles/iam.securityAdmin",
        "roles/iam.roleAdmin",
        "roles/iam.serviceAccountAdmin",
        "roles/iam.serviceAccountKeyAdmin",
        "roles/iam.serviceAccountTokenCreator",
        "roles/iam.serviceAccountUser",
        "roles/iam.workloadIdentityPoolAdmin",
        "roles/storage.admin",
      ]),
    )) == 0
    error_message = "Ni owner, ni editor, ni administración de IAM en todo el proyecto."
  }

  assert {
    condition     = toset([for k, m in google_project_iam_member.ci : m.role if startswith(k, "plan ")]) == toset(local.read_roles)
    error_message = "La cuenta de plan solo lee."
  }

  assert {
    condition     = alltrue([for a in keys(google_service_account_iam_member.ci_act_as) : !endswith(a, "-ci") && !endswith(a, "-ci-apply")])
    error_message = "La CI no puede actuar como sus propias cuentas."
  }
}

run "the_state_of_this_module_is_out_of_reach" {
  command = plan

  assert {
    condition     = google_project_iam_member.ci_apply_buckets.condition[0].expression == "!resource.name.startsWith('projects/_/buckets/proyecto-de-prueba-tfstate')"
    error_message = "storage.admin no alcanza al bucket del estado."
  }

  assert {
    condition     = alltrue([for m in google_storage_bucket_iam_member.ci_state : strcontains(m.condition[0].expression, "/objects/infra/gcp/')")])
    error_message = "Del bucket del estado, solo infra/gcp/ (no infra/gcp-bootstrap/)."
  }

  assert {
    condition     = google_storage_bucket_iam_member.ci_state["plan"].role == "roles/storage.objectViewer"
    error_message = "El plan no escribe el estado."
  }
}
