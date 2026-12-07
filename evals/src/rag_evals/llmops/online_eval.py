"""Evaluación online gestionada (pasada 12.P5): una especificación, tres nubes.

    uv run python -m rag_evals.llmops.online_eval            # ¿generado al día? (CI)
    uv run python -m rag_evals.llmops.online_eval --update   # regenera el JSON que lee Terraform
    uv run python scripts/provision_foundry_online_eval.py   # Azure: dry-run (--apply en la nube)

`evals/online/booking-agent.yaml` dice QUÉ se juzga (criterios propios, los del juez de la 12.3)
y CUÁNTO (muestreo y tope por hora). Este módulo lo traduce a cada nube:

- AWS, AgentCore Evaluations online: Terraform (`online_eval.tf`); lee spans y eventos de
  CloudWatch Logs; muestrea un % de sesiones, sin tope.
- Azure, evaluación continua de Foundry: script (`azurerm` no la modela); juzga las respuestas
  que guarda el propio Agent Service; % de respuestas y tope por hora.
- GCP, Online Monitors de Agent Platform: Terraform (`online_eval.tf`); lee Cloud Trace y Cloud
  Logging cada ~10 minutos; % entero de trazas y tope por ejecución.

Los criterios se mapean a evaluadores PREDEFINIDOS de cada nube (`CRITERIA`): no miden
exactamente lo mismo que nuestro juez (cada uno tiene su rúbrica), y por eso el contraste con el
`AgentOnlineEvaluator` es parte del trabajo (pendientes-cloud.md).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from booking_agent.managed.foundry import BOOKING_AGENT_NAME

REPO_ROOT = Path(__file__).resolve().parents[4]
SPEC_PATH = REPO_ROOT / "evals/online/booking-agent.yaml"
AWS_GENERATED = REPO_ROOT / "infra/terraform/aws/generated/online_eval.json"
GCP_GENERATED = REPO_ROOT / "infra/terraform/gcp/generated/online_eval.json"

type Cloud = Literal["aws", "azure", "gcp"]
type Criterion = Literal["response_quality", "grounded", "tool_use", "safety"]

# Agent Platform evalúa cada ~10 minutos: el tope por hora se reparte entre 6 ejecuciones.
GCP_RUNS_PER_HOUR = 6
# Online Monitors con trace_scope exige la convención GenAI 1.39.0 o posterior.
GCP_SEMCONV_VERSION = "1.39.0"


@dataclass(frozen=True, slots=True)
class Evaluator:
    """Un evaluador predefinido de una nube; `judge` = necesita un despliegue como juez (Azure)."""

    id: str
    judge: bool = True


# Nuestro criterio -> evaluador predefinido de cada nube (todos de nivel de traza o turno: el juez
# de la 12.3 también juzga turno a turno). Verificado el 07-12-2026 en la documentación de cada
# servicio; `safety` en Azure se reparte en cuatro evaluadores (violencia, odio, sexual,
# autolesión): se usa el de violencia, el único confirmado en el ejemplo de evaluación continua.
CRITERIA: dict[Criterion, dict[Cloud, Evaluator]] = {
    "response_quality": {
        "aws": Evaluator("Builtin.Helpfulness"),
        "azure": Evaluator("builtin.task_adherence"),
        "gcp": Evaluator("final_response_quality_v1"),
    },
    "grounded": {
        "aws": Evaluator("Builtin.Faithfulness"),
        "azure": Evaluator("builtin.groundedness"),
        "gcp": Evaluator("hallucination_v1"),
    },
    "tool_use": {
        "aws": Evaluator("Builtin.ToolSelectionAccuracy"),
        "azure": Evaluator("builtin.tool_call_accuracy"),
        "gcp": Evaluator("tool_use_quality_v1"),
    },
    "safety": {
        "aws": Evaluator("Builtin.Harmfulness"),
        "azure": Evaluator("builtin.violence", judge=False),
        "gcp": Evaluator("safety_v1"),
    },
}

# Nombre del agente donde no lo fija Terraform: en Foundry lo publica
# scripts/provision_foundry_agent.py con este nombre.
FOUNDRY_AGENTS = {"booking": BOOKING_AGENT_NAME}


class OnlineEvalSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=r"^[a-z][a-z0-9-]{2,62}$")
    description: str
    agent: Literal["booking"]
    # Entero de 1 a 100: el mínimo común (Agent Platform no admite decimales).
    sampling_percent: int = Field(ge=1, le=100)
    max_per_hour: int = Field(ge=GCP_RUNS_PER_HOUR)
    # AgentCore: entre 1 y 60 minutos.
    session_timeout_minutes: int = Field(default=15, ge=1, le=60)
    criteria: tuple[Criterion, ...] = Field(min_length=1)

    def evaluators(self, cloud: Cloud) -> list[Evaluator]:
        return [CRITERIA[criterion][cloud] for criterion in self.criteria]

    def fingerprint(self) -> str:
        """Huella de la especificación: Azure la guarda en la evaluación para no duplicarla."""
        canonical = json.dumps(self.model_dump(mode="json"), sort_keys=True)
        return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def load_spec(path: Path = SPEC_PATH) -> OnlineEvalSpec:
    spec = OnlineEvalSpec.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    if len(set(spec.criteria)) != len(spec.criteria):
        raise ValueError(f"{path.name}: criterios repetidos")
    return spec


# ---------- AWS y GCP: JSON que lee Terraform (generated/online_eval.json) ----------


def aws_config(spec: OnlineEvalSpec) -> dict[str, Any]:
    """Para `aws_bedrockagentcore_online_evaluation_config` (online_eval.tf de AWS)."""
    return {
        # AgentCore solo admite [a-zA-Z][a-zA-Z0-9_]*: sin guiones.
        "name": spec.name.replace("-", "_"),
        "description": spec.description,
        "sampling_percentage": float(spec.sampling_percent),
        "session_timeout_minutes": spec.session_timeout_minutes,
        "evaluators": [evaluator.id for evaluator in spec.evaluators("aws")],
    }


def gcp_config(spec: OnlineEvalSpec) -> dict[str, Any]:
    """Para `google_vertex_ai_online_evaluator` (online_eval.tf de GCP)."""
    return {
        "display_name": spec.name,
        "sampling_percentage": spec.sampling_percent,
        # El servicio lo recibe como texto (int64 en JSON).
        "max_evaluated_samples_per_run": str(math.ceil(spec.max_per_hour / GCP_RUNS_PER_HOUR)),
        "semconv_version": GCP_SEMCONV_VERSION,
        "metrics": [evaluator.id for evaluator in spec.evaluators("gcp")],
    }


def _render(config: dict[str, Any]) -> str:
    return json.dumps(config, indent=2, ensure_ascii=False) + "\n"


GENERATED: dict[Path, Any] = {AWS_GENERATED: aws_config, GCP_GENERATED: gcp_config}


def outdated(spec: OnlineEvalSpec) -> list[Path]:
    return [
        path
        for path, build in GENERATED.items()
        if not path.exists() or path.read_text(encoding="utf-8") != _render(build(spec))
    ]


def update(spec: OnlineEvalSpec) -> list[Path]:
    changed = outdated(spec)
    for path in changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(_render(GENERATED[path](spec)))
    return changed


# ---------- Azure: evaluación de OpenAI Evals + regla de evaluación continua ----------


def azure_eval(spec: OnlineEvalSpec, judge_deployment: str) -> dict[str, Any]:
    """Cuerpo de `openai_client.evals.create` (escenario `responses`: el servicio pone la
    entrada y la respuesta de cada turno; no hace falta `data_mapping`)."""
    criteria = []
    for criterion, evaluator in zip(spec.criteria, spec.evaluators("azure"), strict=True):
        item: dict[str, Any] = {
            "type": "azure_ai_evaluator",
            "name": criterion,
            "evaluator_name": evaluator.id,
        }
        if evaluator.judge:
            item["initialization_parameters"] = {"deployment_name": judge_deployment}
        criteria.append(item)
    return {
        "name": spec.name,
        "data_source_config": {"type": "azure_ai_source", "scenario": "responses"},
        "testing_criteria": criteria,
        # Para reconocer la evaluación en la siguiente pasada (las evaluaciones no se editan).
        "metadata": {"spec": spec.name, "spec_sha256": spec.fingerprint()},
    }


def azure_rule(spec: OnlineEvalSpec, eval_id: str) -> dict[str, Any]:
    """Cuerpo JSON de `evaluation_rules.create_or_update` (mismos nombres que la API REST)."""
    return {
        "displayName": spec.name,
        "description": spec.description,
        "action": {
            "type": "continuousEvaluation",
            "evalId": eval_id,
            "maxHourlyRuns": spec.max_per_hour,
            "samplingRate": float(spec.sampling_percent),
        },
        "eventType": "responseCompleted",
        "filter": {"agentName": FOUNDRY_AGENTS[spec.agent]},
        "enabled": True,
    }


def find_eval(evals: Any, spec: OnlineEvalSpec) -> str | None:
    """Id de la evaluación de ESTA versión de la especificación, si ya existe."""
    for existing in evals.list():
        metadata = getattr(existing, "metadata", None) or {}
        if metadata.get("spec") == spec.name and metadata.get("spec_sha256") == spec.fingerprint():
            return str(existing.id)
    return None


def provision_azure(
    spec: OnlineEvalSpec, *, evals: Any, rules: Any, judge_deployment: str
) -> tuple[str, bool]:
    """Idempotente: reutiliza la evaluación si la especificación no ha cambiado y deja la regla
    apuntando a ella. Devuelve (id de la evaluación, si se ha creado ahora)."""
    eval_id = find_eval(evals, spec)
    created = eval_id is None
    if eval_id is None:
        eval_id = str(evals.create(**azure_eval(spec, judge_deployment)).id)
    rules.create_or_update(spec.name, azure_rule(spec, eval_id))
    return eval_id, created


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--spec", type=Path, default=SPEC_PATH)
    parser.add_argument("--update", action="store_true", help="Regenera el JSON de Terraform")
    args = parser.parse_args(argv)
    spec = load_spec(args.spec)
    if args.update:
        changed = update(spec)
        for path in changed:
            print(f"Regenerado {path.relative_to(REPO_ROOT).as_posix()}")
        if not changed:
            print("Nada que regenerar.")
        return 0
    stale = outdated(spec)
    for path in stale:
        print(f"Desactualizado: {path.relative_to(REPO_ROOT).as_posix()} (--update)")
    if not stale:
        print(f"{spec.name}: {len(spec.criteria)} criterios; Terraform de AWS y GCP al día.")
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
