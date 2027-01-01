"""Fase 13.2: el resumen del plan de AWS que la CI publica en un repositorio público."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2] / "infra" / "terraform" / "aws" / "ci" / "plan_summary.py"
)


@pytest.fixture(scope="module")
def summary() -> ModuleType:
    spec = importlib.util.spec_from_file_location("plan_summary", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _change(address: str, *actions: str, after: Any = None) -> dict[str, Any]:
    return {"address": address, "change": {"actions": list(actions), "after": after}}


PLAN = {
    "resource_changes": [
        _change('aws_budgets_budget.this["monthly"]', "update", after={"limit_amount": "35.16"}),
        _change("aws_sqs_queue.a", "no-op"),
        _change("data.aws_caller_identity.current", "read"),
        _change("aws_iam_role.x", "delete", "create"),
        _change("aws_s3_bucket.y", "delete"),
        _change("aws_s3_bucket.z", "create", after={"bucket": "secreto-de-la-cuenta"}),
    ]
}


def test_only_changes_are_listed_sorted_by_address(summary: ModuleType) -> None:
    assert summary.changed_resources(PLAN) == [
        ("update", 'aws_budgets_budget.this["monthly"]'),
        ("delete+create", "aws_iam_role.x"),
        ("delete", "aws_s3_bucket.y"),
        ("create", "aws_s3_bucket.z"),
    ]


def test_counts_destroys_and_replacements(summary: ModuleType) -> None:
    outputs, _ = summary.summarize(summary.changed_resources(PLAN), "PR #1")

    assert outputs["changes"] == "4"
    assert outputs["destroys"] == "2"
    assert len(outputs["digest"]) == 64


def test_markdown_never_shows_values(summary: ModuleType) -> None:
    _, markdown = summary.summarize(summary.changed_resources(PLAN), "PR #1")

    assert "| delete+create | `aws_iam_role.x` |" in markdown
    assert "secreto-de-la-cuenta" not in markdown
    assert "35.16" not in markdown


def test_digest_depends_on_changes_not_on_order_or_values(summary: ModuleType) -> None:
    shuffled = {"resource_changes": list(reversed(PLAN["resource_changes"]))}
    other_value = {
        "resource_changes": [
            _change("aws_s3_bucket.z", "create", after={"bucket": "otro"}),
            *PLAN["resource_changes"][:-1],
        ]
    }
    one_more = {
        "resource_changes": [*PLAN["resource_changes"], _change("aws_sqs_queue.b", "create")]
    }

    def digest(plan: dict[str, Any]) -> str:
        outputs, _ = summary.summarize(summary.changed_resources(plan), "t")
        return str(outputs["digest"])

    assert digest(shuffled) == digest(PLAN) == digest(other_value)
    assert digest(one_more) != digest(PLAN)


def test_empty_plan(summary: ModuleType) -> None:
    outputs, markdown = summary.summarize(summary.changed_resources({"format_version": "1.2"}), "t")

    assert outputs["changes"] == "0"
    assert outputs["destroys"] == "0"
    assert "Sin cambios" in markdown


def _member(email: str) -> dict[str, Any]:
    address = f'google_service_account_iam_member.app_impersonation["user:{email}"]'
    return {"resource_changes": [_change(address, "create")]}


def test_emails_are_hidden_but_still_count_for_the_digest(summary: ModuleType) -> None:
    """15.5: una clave de `for_each` puede ser un correo; cambiar de persona es otro plan."""
    one, markdown = summary.summarize(summary.changed_resources(_member("ana@example.com")), "t")
    other, _ = summary.summarize(summary.changed_resources(_member("eva@example.com")), "t")

    assert "ana@example.com" not in markdown
    assert 'app_impersonation["user:<correo>"]' in markdown
    assert one["digest"] != other["digest"]


def test_aws_output_is_unchanged_and_gcp_names_its_module(summary: ModuleType) -> None:
    rows = summary.changed_resources(PLAN)
    outputs, markdown = summary.summarize(rows, "PR #1")
    gcp_outputs, gcp_markdown = summary.summarize(rows, "main", "infra/terraform/gcp")

    assert markdown.startswith("### terraform plan de `infra/terraform/aws` (PR #1)\n")
    # Huella de este plan con el script anterior a la 15.5.
    assert outputs["digest"] == "d9ac1aba32430819a45f98c14401d8269a72b0b22325df2afcb073f457c13321"
    assert gcp_markdown.startswith("### terraform plan de `infra/terraform/gcp` (main)\n")
    assert gcp_outputs == outputs
