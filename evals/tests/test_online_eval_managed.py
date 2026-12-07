"""Evaluación online gestionada (pasada 12.P5): una especificación traducida a tres nubes.

Sin red ni coste: el JSON que lee Terraform (AWS y GCP) debe estar al día con la especificación,
y el aprovisionamiento de Foundry se prueba con dobles y con los modelos reales del SDK.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from azure.ai.projects.models import ContinuousEvaluationRuleAction, EvaluationRule
from pydantic import ValidationError

from rag_evals.llmops.online_eval import (
    CRITERIA,
    FOUNDRY_AGENTS,
    GCP_RUNS_PER_HOUR,
    OnlineEvalSpec,
    aws_config,
    azure_eval,
    azure_rule,
    gcp_config,
    load_spec,
    main,
    outdated,
    provision_azure,
)


@pytest.fixture(scope="module")
def spec() -> OnlineEvalSpec:
    return load_spec()


def _spec(**changes: Any) -> OnlineEvalSpec:
    base: dict[str, Any] = {
        "name": "booking-agent-online",
        "description": "x",
        "agent": "booking",
        "sampling_percent": 10,
        "max_per_hour": 60,
        "criteria": ["response_quality", "safety"],
    }
    return OnlineEvalSpec.model_validate(base | changes)


def test_generated_terraform_is_up_to_date(spec: OnlineEvalSpec) -> None:
    # Si falla: uv run python -m rag_evals.llmops.online_eval --update
    assert outdated(spec) == []
    assert main([]) == 0


def test_every_criterion_has_a_predefined_evaluator_in_each_cloud() -> None:
    for clouds in CRITERIA.values():
        assert set(clouds) == {"aws", "azure", "gcp"}
        assert clouds["aws"].id.startswith("Builtin.")
        assert clouds["azure"].id.startswith("builtin.")
        # Online Monitors con trace_scope: solo métricas de traza (las de sesión son multi_turn_*).
        assert re.fullmatch(r"[a-z_]+_v\d", clouds["gcp"].id)
        assert not clouds["gcp"].id.startswith("multi_turn_")


@pytest.mark.parametrize(
    "changes",
    [
        {"sampling_percent": 0},
        {"sampling_percent": 101},
        {"sampling_percent": 2.5},  # Agent Platform solo admite enteros
        {"max_per_hour": GCP_RUNS_PER_HOUR - 1},  # GCP se quedaría sin muestras por ejecución
        {"session_timeout_minutes": 61},
        {"criteria": []},
        {"criteria": ["latency"]},
        {"agent": "orchestrator"},
        {"name": "Booking_Agent"},
    ],
)
def test_the_spec_rejects_what_some_cloud_would_not_accept(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _spec(**changes)


def test_repeated_criteria_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "x.yaml"
    path.write_text(
        "name: x-online\ndescription: x\nagent: booking\nsampling_percent: 5\n"
        "max_per_hour: 6\ncriteria: [safety, safety]\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="repetidos"):
        load_spec(path)


def test_aws_and_gcp_translate_the_same_criteria(spec: OnlineEvalSpec) -> None:
    aws, gcp = aws_config(spec), gcp_config(spec)
    assert re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]*", aws["name"])  # AgentCore: sin guiones
    assert len(aws["evaluators"]) == len(gcp["metrics"]) == len(spec.criteria)
    assert aws["sampling_percentage"] == gcp["sampling_percentage"] == spec.sampling_percent


def test_gcp_spreads_the_hourly_cap_over_its_runs() -> None:
    assert gcp_config(_spec(max_per_hour=60))["max_evaluated_samples_per_run"] == "10"
    # Redondea hacia arriba: con 61 por hora no se queda corto.
    assert gcp_config(_spec(max_per_hour=61))["max_evaluated_samples_per_run"] == "11"


def test_azure_only_gives_a_judge_to_the_ai_assisted_evaluators(spec: OnlineEvalSpec) -> None:
    body = azure_eval(spec, "juez")
    assert body["data_source_config"] == {"type": "azure_ai_source", "scenario": "responses"}
    by_name = {item["name"]: item for item in body["testing_criteria"]}
    assert set(by_name) == set(spec.criteria)
    assert by_name["response_quality"]["initialization_parameters"] == {"deployment_name": "juez"}
    # Violencia es de Content Safety: sin despliegue de juez.
    assert "initialization_parameters" not in by_name["safety"]
    assert body["metadata"]["spec_sha256"] == spec.fingerprint()


def test_the_azure_rule_is_a_valid_sdk_model(spec: OnlineEvalSpec) -> None:
    rule = EvaluationRule(azure_rule(spec, "eval_123"))
    action = rule.action
    assert isinstance(action, ContinuousEvaluationRuleAction)
    assert action.eval_id == "eval_123"
    assert action.max_hourly_runs == spec.max_per_hour
    assert action.sampling_rate == spec.sampling_percent
    assert rule.event_type == "responseCompleted"
    assert rule.filter is not None and rule.filter.agent_name == FOUNDRY_AGENTS["booking"]


def test_the_fingerprint_changes_with_the_spec() -> None:
    assert _spec().fingerprint() == _spec().fingerprint()
    assert _spec().fingerprint() != _spec(sampling_percent=20).fingerprint()


# ---------- Aprovisionamiento de Foundry con dobles ----------


@dataclass
class _Eval:
    id: str
    metadata: dict[str, str]


@dataclass
class FakeEvals:
    created: list[dict[str, Any]] = field(default_factory=list)

    def list(self) -> list[_Eval]:
        return [_Eval(f"eval_{n}", body["metadata"]) for n, body in enumerate(self.created)]

    def create(self, **body: Any) -> _Eval:
        self.created.append(body)
        return _Eval(f"eval_{len(self.created) - 1}", body["metadata"])


@dataclass
class FakeRules:
    rules: dict[str, dict[str, Any]] = field(default_factory=dict)

    def create_or_update(self, rule_id: str, body: dict[str, Any]) -> None:
        self.rules[rule_id] = body


def test_foundry_provisioning_is_idempotent_and_follows_spec_changes() -> None:
    evals, rules = FakeEvals(), FakeRules()

    assert provision_azure(_spec(), evals=evals, rules=rules, judge_deployment="j") == (
        "eval_0",
        True,
    )
    # Misma especificación: reutiliza la evaluación (no se duplican).
    assert provision_azure(_spec(), evals=evals, rules=rules, judge_deployment="j") == (
        "eval_0",
        False,
    )
    # Especificación cambiada: otra evaluación y la regla pasa a apuntar a ella.
    changed = _spec(sampling_percent=20)
    assert provision_azure(changed, evals=evals, rules=rules, judge_deployment="j") == (
        "eval_1",
        True,
    )
    assert len(evals.created) == 2
    rule = rules.rules["booking-agent-online"]
    assert rule["action"]["evalId"] == "eval_1"
    assert rule["action"]["samplingRate"] == 20
