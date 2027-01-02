"""Fase 15.5: lo que la CI de GCP enseña en un repositorio público y lo que no puede aplicar."""

import importlib.util
import re
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
CI = ROOT / "infra" / "terraform" / "gcp" / "ci"
WORKFLOW = ROOT / ".github" / "workflows" / "terraform-gcp.yml"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"gcp_ci_{name}", CI / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("para user:ana.perez@example.com:", "para user:<correo>:"),
        ("projects/mi-proyecto/topics/t", "projects/<proyecto>/topics/t"),
        ("sa app@mi-proyecto.iam.gserviceaccount.com", "sa app@<proyecto>.iam.gserviceaccount.com"),
        ("service-123456789012@gcp-sa-pubsub.iam.gserviceaccount.com", "<correo>"),
        ("projects/123456789012/locations", "projects/<número>/locations"),
        ("billingAccounts/0A1B2C-3D4E5F-678901", "billingAccounts/<facturación>"),
        ("GET https://x-abc123-ez.a.run.app/health: 403", "GET <url> 403"),
        ("desde 203.0.113.7 y 2001:db8:85a3::8a2e", "desde <ip> y <ip>"),
        ("desde 2001:db8::1, puerto 443", "desde <ip>, puerto 443"),
        ("Creation complete after 1m55s", "Creation complete after 1m55s"),
        ("provider 8.10.0 at 17:22:35", "provider 8.10.0 at 17:22:35"),
    ],
)
def test_errors_do_not_leak_project_data(line: str, expected: str) -> None:
    assert _load("redact").redact(line, "mi-proyecto") == expected


def _change(kind: str, name: str, *actions: str, key: str = "") -> dict[str, Any]:
    address = f'{kind}.{name}["{key}"]' if key else f"{kind}.{name}"
    return {"type": kind, "name": name, "address": address, "change": {"actions": list(actions)}}


def test_identities_and_project_roles_are_applied_by_a_person() -> None:
    plan = {
        "resource_changes": [
            _change("google_cloud_run_v2_service", "retrieval", "update"),
            _change("google_cloud_run_v2_service_iam_member", "edge", "create"),
            _change("google_service_account", "app", "no-op"),
            _change("google_service_account", "nueva", "create"),
            _change(
                "google_service_account_iam_member", "dev", "create", key="user:ana@example.com"
            ),
            _change("google_project_iam_member", "app", "delete", "create"),
            _change("google_project_iam_custom_role", "sweeper", "update"),
            _change("google_iam_workload_identity_pool", "github", "update"),
        ]
    }

    assert _load("local_only").local_only(plan) == [
        "google_iam_workload_identity_pool.github",
        "google_project_iam_custom_role.sweeper",
        "google_project_iam_member.app",
        "google_service_account.nueva",
        "google_service_account_iam_member.dev",
    ]
    assert _load("local_only").local_only({"resource_changes": plan["resource_changes"][:3]}) == []


def test_workflow_gives_no_credentials_to_pull_requests() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))

    assert "pull_request" not in code
    assert "vars.GCP_TERRAFORM_ENABLED == 'true' && github.ref == 'refs/heads/main'" in code
    assert "environment: gcp-apply" in code
    assert "upload-artifact" not in code
    uses = re.findall(r"uses: (\S+)", code)
    assert uses and all(re.search(r"@[0-9a-f]{40}$", action) for action in uses)


def test_every_guard_runs_before_the_apply() -> None:
    apply_job = WORKFLOW.read_text(encoding="utf-8").split("\n  apply:\n")[1]
    steps = re.findall(r"- name: (.+)", apply_job)

    assert steps[-4:] == [
        "Es el plan aprobado",
        "Sin destroy ni reemplazo no aprobado",
        "Sin identidades ni permisos del proyecto",
        "apply del plan leído",
    ]
    assert "continue-on-error" not in apply_job
