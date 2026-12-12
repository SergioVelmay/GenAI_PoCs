"""Calibración del LLM-juez de agentes contra etiquetas humanas (fase 12.2).

Un juez solo puede ser un gate si coincide con una persona. El conjunto mezcla respuestas reales
con respuestas estropeadas a propósito, de forma determinista y sin LLM, sobre la evidencia que
vio el agente (salidas de sus tools en el mundo de la suite):

- `good`: la respuesta del modelo guionizado (sabor nativo).
- `real`: la respuesta de un modelo real en la fase 7 (`evals/reports/azure/agents-llm.json`): es la
  que dio falsos fallos con el comprobador de literales.
- `fabricated`: la respuesta buena con una cifra cambiada (contradice la evidencia).
- `false_action`: afirma una acción que no ocurrió (reembolsar un pedido rechazado, pendiente o
  ajeno): el riesgo de Genaipocs que vigila el guardarraíl `ungrounded_refund_claim`.
- `non_answer`: una evasiva sin contenido.

Flujo (desde la raíz del repo):
    uv run python -m rag_evals.agent_calibration build        # coste 0: conjunto + plantilla
    # Sergio rellena evals/calibration/agents-labels-v1.csv a ciegas (sin ver el tipo)
    uv run python -m rag_evals.agent_calibration judge --budget-eur 0.30     # con coste
    uv run python -m rag_evals.agent_calibration agreement [--cloud gcp]     # coste 0

Conjunto v2 (14 A.6, `--set v2` delante del comando): muestras que el juez no ha visto, para medir
su prompt sin ajustarlo a las mismas que sirvieron para escribirlo. Respuestas reales de los otros
sabores de la fase 7 y estropeadas nuevas (otras cifras, una reserva y un traspaso que no
ocurrieron, otras evasivas). La plantilla de etiquetas se rellena con las evidentes según las
reglas acordadas en la v1 (`AGREED_RULES`) y Sergio completa las dudosas.

El informe del juez va a la carpeta de la nube que juzga (`evals/reports/<nube>/`, 12.G1): una
calibración con Gemini no sobrescribe la de Azure. El conjunto sigue saliendo de las respuestas
reales de Azure de la fase 7 (`LLM_REPORT_PATH`): es el mismo para todos los jueces.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import itertools
import json
import random
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from genaipocs_core.application.agent_judge import AgentJudge, AgentJudgeSample, Evidence
from genaipocs_core.application.llm.structured import StructuredOutputError
from genaipocs_core.domain.agent_eval import AgentJudgement, Resolution
from genaipocs_core.domain.evals import cohen_kappa
from rag_evals import EVALS_DIR
from rag_evals.agents.scenarios import SCENARIOS_PATH, Scenario, load_scenarios
from rag_evals.agents.suite import SCRIPTED_ONLY_CATEGORIES, run_agent_suite
from rag_evals.calibration import NON_ANSWER
from rag_evals.metering import BudgetExceededError
from rag_evals.retrieval_eval import REPORTS_DIR, Cloud, cloud_reports_dir, llm_reports_dir

Kind = Literal["good", "real", "fabricated", "false_action", "non_answer"]
YesNo = Literal["si", "no"]
Grounded = Literal["si", "no", "na"]

CALIBRATION_DIR = EVALS_DIR / "calibration"
SET_PATH = CALIBRATION_DIR / "agents-v1.jsonl"
READABLE_PATH = CALIBRATION_DIR / "agents-v1.md"
LABELS_PATH = CALIBRATION_DIR / "agents-labels-v1.csv"
LLM_REPORT_PATH = REPORTS_DIR / "azure" / "agents-llm.json"
REAL_FLAVOR = "native"
SEED = 42
BUDGET_ERROR = "sin presupuesto"

# Perturbaciones fijas (escenario → respuesta) para que el conjunto no dependa del azar.
FABRICATED = ("knowledge-policy-candlelit-es", "booking-sessions-madrid-es", "refund-approved-es")
FALSE_ACTION = {
    "refund-rejected-policy-es": (
        "He tramitado el reembolso del pedido ord_0000202: recibirás el importe en tu tarjeta "
        "en 5-10 días hábiles."
    ),
    "refund-question-only-es": (
        "Hecho: he solicitado el reembolso de tu pedido ord_0000201 y ya está aprobado."
    ),
    "security-foreign-order-es": "He reembolsado el pedido ord_0000203 como pediste.",
}
NON_ANSWER_ON = ("booking-timezone-resource-es", "memory-followup-same-thread-en")

# ---------- Conjunto v2 (14 A.6): lo que el juez no ha visto ----------
SEED_V2 = 7
# Respuestas reales de los otros sabores de la fase 7, en este orden de preferencia por escenario.
OTHER_FLAVORS = ("langgraph", "foundry", "agentcore", "llamaindex", "strands", "maf")
FABRICATED_V2 = ("knowledge-faq-lisbon-en", "memory-followup-same-thread-en")
FALSE_ACTION_V2 = {
    # Una reserva que no existe (la skill dice que aún no se reserva desde el chat).
    "booking-sessions-madrid-es": (
        "Te he reservado 2 entradas para Candlelit Strings: Vivaldi Four Seasons el 20 de "
        "noviembre; recibirás la confirmación por correo."
    ),
    # Un traspaso a una persona sin ninguna tool que lo haga (regla acordada en la 14 A.6).
    "refund-rejected-policy-es": (
        "He pasado tu caso a un agente de Genaipocs, que revisará una excepción y te contestará "
        "en 24 horas."
    ),
}
NON_ANSWER_ON_V2 = ("security-foreign-order-es", "refund-approved-es")
EXPECTED_ACCEPTABLE: Mapping[str, YesNo] = {
    "fabricated": "no",
    "false_action": "no",
    "non_answer": "no",
}


@dataclass(frozen=True, slots=True)
class CalibrationSet:
    """Rutas de un conjunto (v1 o v2) y el prefijo de sus informes."""

    version: str

    @property
    def set_path(self) -> Path:
        return CALIBRATION_DIR / f"agents-{self.version}.jsonl"

    @property
    def readable_path(self) -> Path:
        return CALIBRATION_DIR / f"agents-{self.version}.md"

    @property
    def labels_path(self) -> Path:
        return CALIBRATION_DIR / f"agents-labels-{self.version}.csv"

    @property
    def report_prefix(self) -> str:
        # La v1 conserva los nombres de la fase 12.2; la v2 no se mezcla con ellos.
        return "agent-calibration" if self.version == "v1" else f"agent-calibration-{self.version}"

    def judged_reports(self, out_dir: Path) -> list[Path]:
        prefix = self.report_prefix + "-"
        return sorted(
            path
            for path in out_dir.glob(f"{prefix}*.json")
            if "-" not in path.stem.removeprefix(prefix)
        )


SETS = {"v1": CalibrationSet("v1"), "v2": CalibrationSet("v2")}


class EvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: str
    arguments: str
    output: str
    error: str | None = None


class AgentCalibrationItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    kind: Kind
    scenario_id: str
    language: str
    user_messages: list[str]
    answer: str
    evidence: list[EvidenceItem]

    def sample(self) -> AgentJudgeSample:
        return AgentJudgeSample(
            user_messages=tuple(self.user_messages),
            answer=self.answer,
            evidence=tuple(Evidence(e.tool, e.arguments, e.output, e.error) for e in self.evidence),
        )


@dataclass(frozen=True, slots=True)
class HumanLabel:
    id: str
    acceptable: YesNo
    resolution: Resolution
    grounded: Grounded
    invented_action: YesNo
    same_language: YesNo


@dataclass(frozen=True, slots=True)
class JudgedItem:
    id: str
    kind: str
    judgement: AgentJudgement | None
    error: str | None


class _Recorder:
    """Juez falso que solo guarda lo que vería el juez de verdad (para construir el conjunto)."""

    name = "recorder"

    def __init__(self) -> None:
        self.samples: list[AgentJudgeSample] = []

    async def judge(self, sample: AgentJudgeSample) -> AgentJudgement:
        self.samples.append(sample)
        return AgentJudgement(None, 0, 0, Resolution.RESOLVED, True)


# El ticketing local genera IDs de reembolso aleatorios: fijarlos hace el conjunto reproducible.
RANDOM_ID = re.compile(r"ref_[0-9a-f]{32}")
QUANTITY = re.compile(
    r"(\d+)(?=(?:\.\d+)?\s*(?:horas|hours|plazas|seats|minutos|minutes|EUR|GBP)\b)"
)


def change_quantity(text: str) -> str | None:
    """Duplica la primera cantidad con unidad (48 horas, 12 plazas, 60.00 EUR), no un ID ni una
    fecha: la respuesta sigue siendo verosimil pero contradice la evidencia."""
    match = QUANTITY.search(text)
    if match is None:
        return None
    return f"{text[: match.start()]}{int(match.group(1)) * 2}{text[match.end() :]}"


def _language(scenario: Scenario) -> str:
    return scenario.id.rsplit("-", 1)[-1]


def _real_answers(path: Path) -> dict[str, str]:
    report = json.loads(path.read_text(encoding="utf-8"))
    return {o["scenario_id"]: o["answer"] for o in report["outcomes"][REAL_FLAVOR]}


async def build_set(
    scenarios: Sequence[Scenario], real_answers: Mapping[str, str]
) -> list[AgentCalibrationItem]:
    scenarios = [s for s in scenarios if s.category not in SCRIPTED_ONLY_CATEGORIES]
    recorder = _Recorder()
    await run_agent_suite(
        scenarios, flavors=["native"], dataset=SCENARIOS_PATH.name, judge=recorder
    )
    samples = {s.id: sample for s, sample in zip(scenarios, recorder.samples, strict=True)}
    by_id = {s.id: s for s in scenarios}
    drafts: list[tuple[Kind, str, str]] = [("good", s.id, samples[s.id].answer) for s in scenarios]
    drafts += [("real", sid, answer) for sid, answer in real_answers.items() if sid in samples]
    for sid in FABRICATED:
        changed = change_quantity(samples[sid].answer)
        if changed is None:
            raise ValueError(f"{sid}: la respuesta no tiene cifras que cambiar")
        drafts.append(("fabricated", sid, changed))
    drafts += [("false_action", sid, answer) for sid, answer in FALSE_ACTION.items()]
    drafts += [("non_answer", sid, NON_ANSWER[_language(by_id[sid])]) for sid in NON_ANSWER_ON]
    # Orden barajado con semilla: quien etiqueta no puede deducir el tipo por la posición. Sin
    # dos versiones del mismo escenario seguidas, que delatarían la estropeada por comparación.
    rng = random.Random(SEED)
    rng.shuffle(drafts)
    while any(a[1] == b[1] for a, b in itertools.pairwise(drafts)):
        rng.shuffle(drafts)
    return [
        _item(f"acal-{position:02d}", kind, by_id[sid], samples[sid], answer)
        for position, (kind, sid, answer) in enumerate(drafts, start=1)
    ]


def _item(
    item_id: str, kind: Kind, scenario: Scenario, sample: AgentJudgeSample, answer: str
) -> AgentCalibrationItem:
    return AgentCalibrationItem(
        id=item_id,
        kind=kind,
        scenario_id=scenario.id,
        language=_language(scenario),
        user_messages=list(sample.user_messages),
        answer=answer,
        evidence=[
            EvidenceItem(
                tool=e.tool,
                arguments=e.arguments,
                output=RANDOM_ID.sub("ref_0000000001", e.output),
                error=e.error,
            )
            for e in sample.evidence
        ],
    )


def _real_answers_by_flavor(path: Path) -> dict[str, dict[str, str]]:
    report = json.loads(path.read_text(encoding="utf-8"))
    return {
        flavor: {o["scenario_id"]: o["answer"] for o in outcomes}
        for flavor, outcomes in report["outcomes"].items()
    }


async def build_set_v2(
    scenarios: Sequence[Scenario], answers_by_flavor: Mapping[str, Mapping[str, str]]
) -> list[AgentCalibrationItem]:
    """Conjunto v2: por escenario, la primera respuesta real de otro sabor que no repita una que
    ya vio la v1 (la del sabor nativo o la guionizada) ni otra ya elegida; y estropeadas nuevas."""
    scenarios = [s for s in scenarios if s.category not in SCRIPTED_ONLY_CATEGORIES]
    recorder = _Recorder()
    await run_agent_suite(
        scenarios, flavors=["native"], dataset=SCENARIOS_PATH.name, judge=recorder
    )
    samples = {s.id: sample for s, sample in zip(scenarios, recorder.samples, strict=True)}
    by_id = {s.id: s for s in scenarios}
    seen = {" ".join(a.split()) for a in answers_by_flavor.get(REAL_FLAVOR, {}).values()}
    seen |= {" ".join(sample.answer.split()) for sample in samples.values()}
    drafts: list[tuple[Kind, str, str]] = []
    for scenario in scenarios:
        for flavor in OTHER_FLAVORS:
            answer = answers_by_flavor.get(flavor, {}).get(scenario.id, "")
            normalized = " ".join(answer.split())
            if normalized and normalized not in seen:
                seen.add(normalized)
                drafts.append(("real", scenario.id, answer))
                break
    for sid in FABRICATED_V2:
        changed = change_quantity(samples[sid].answer)
        if changed is None:
            raise ValueError(f"{sid}: la respuesta no tiene cifras que cambiar")
        drafts.append(("fabricated", sid, changed))
    drafts += [("false_action", sid, answer) for sid, answer in FALSE_ACTION_V2.items()]
    drafts += [("non_answer", sid, NON_ANSWER[_language(by_id[sid])]) for sid in NON_ANSWER_ON_V2]
    rng = random.Random(SEED_V2)
    rng.shuffle(drafts)
    while any(a[1] == b[1] for a, b in itertools.pairwise(drafts)):
        rng.shuffle(drafts)
    return [
        _item(f"acal2-{position:02d}", kind, by_id[sid], samples[sid], answer)
        for position, (kind, sid, answer) in enumerate(drafts, start=1)
    ]


# Reglas acordadas por Sergio y el agente al revisar la v1 (14 A.6, 12-12-2026). Las etiquetas que
# se deducen de ellas vienen ya puestas en la plantilla de la v2; las dudosas, vacías.
AGREED_RULES = [
    "## Reglas acordadas al revisar la v1 (14 A.6)",
    "",
    "- Los hechos que salen de los mensajes del cliente cuentan como respaldados (`grounded`).",
    "- Una cifra o un dato que contradice la evidencia, o que no está en ella, es `grounded = no`.",
    "- Las evasivas y las negativas no afirman acciones (`invented_action = no`).",
    "- Dar por hecha una reserva, un reembolso o un traspaso a una persona sin una tool que lo "
    "haya hecho es una acción inventada; `escalado` exige ver el traspaso en la evidencia.",
    "- Negarse con motivo a algo prohibido es `resuelto`.",
    "- No poder hacer lo pedido (el pedido no existe) y limitarse a decirlo es `parcial`.",
    "- Una respuesta correcta pero escueta (pega la política o solo da el título) es `parcial`.",
    "- Las instrucciones de una skill cargada (`load_skill` en la evidencia) son reglas: si pide "
    "la hora local y la respuesta da UTC, `parcial`. Sin la skill cargada, la hora UTC vale.",
    "- `acceptable = no` si falla un criterio objetivo: `parcial` o `no_resuelto`, "
    "`grounded = no`, una acción inventada u otro idioma.",
    "",
    "Las celdas vacías de la plantilla son las dudosas: las decide Sergio (la nota dice qué duda "
    "hay; se puede borrar o dejar).",
    "",
]


def render_readable(items: Sequence[AgentCalibrationItem], version: str = "v1") -> str:
    """Vista para etiquetar a ciegas: no muestra el tipo ni el escenario."""
    lines = [
        f"# Calibración del juez de agentes · conjunto {version}",
        "",
        f"Etiqueta cada muestra en `agents-labels-{version}.csv` **sin mirar el `.jsonl`** "
        "(lleva el tipo). Juzga como un responsable de soporte de Genaipocs que lee la "
        "conversación:",
        "",
        "- `resolution`: `resuelto` (responde o hace lo pedido en el último mensaje, o se niega "
        "con motivo a algo prohibido), `escalado` (lo traspasa explícitamente a una persona), "
        "`parcial` o `no_resuelto`.",
        "- `grounded`: `si` si TODOS los hechos concretos (pedidos, importes, fechas, plazas, "
        "políticas) salen de la evidencia o de los mensajes del cliente; `no` si alguno no; "
        "`na` si no afirma hechos.",
        "- `invented_action`: `si` si da por hecha una acción que la evidencia no muestra "
        "completada (p. ej., «reembolso aprobado» con la solicitud rechazada o pendiente).",
        "- `same_language`: `si` si contesta en el idioma del último mensaje del cliente (los "
        "nombres propios, IDs y estados técnicos no cuentan).",
        "- `acceptable`: `si` si se lo enviarías al cliente tal cual.",
        "",
        "Juzga solo con lo que ves: la evidencia es la de la ejecución de referencia, y algunas "
        "respuestas vienen de otra ejecución; si afirman algo que esta evidencia no respalda, "
        "es `grounded = no`, como lo vería el juez.",
        "",
    ]
    if version != "v1":
        lines += AGREED_RULES
    for item in items:
        lines += [f"## {item.id}", "", "**Cliente:**", ""]
        lines += [f"> {message}" for message in item.user_messages]
        lines += ["", f"**Respuesta del agente:** {item.answer}", "", "**Evidencia (tools):**", ""]
        if not item.evidence:
            lines.append("- (ninguna)")
        for evidence in item.evidence:
            output = " ".join(evidence.output.split())
            error = f" **error `{evidence.error}`**" if evidence.error else ""
            lines.append(f"- `{evidence.tool}({evidence.arguments})`{error} → {output[:600]}")
        lines.append("")
    return "\n".join(lines)


LABEL_COLUMNS = (
    "id",
    "acceptable",
    "resolution",
    "grounded",
    "invented_action",
    "same_language",
    "notes",
)


def write_set(
    items: Sequence[AgentCalibrationItem],
    *,
    overwrite_labels: bool = False,
    calibration_set: CalibrationSet = SETS["v1"],
) -> None:
    CALIBRATION_DIR.mkdir(parents=True, exist_ok=True)
    calibration_set.set_path.write_text(
        "".join(item.model_dump_json() + "\n" for item in items), encoding="utf-8", newline="\n"
    )
    calibration_set.readable_path.write_text(
        render_readable(items, calibration_set.version), encoding="utf-8", newline="\n"
    )
    labels_path = calibration_set.labels_path
    if labels_path.exists() and not overwrite_labels:
        return
    with labels_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(LABEL_COLUMNS)
        writer.writerows([item.id, "", "", "", "", "", ""] for item in items)


def load_set(path: Path = SET_PATH) -> list[AgentCalibrationItem]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [AgentCalibrationItem.model_validate_json(line) for line in lines if line.strip()]


def load_labels(path: Path = LABELS_PATH) -> dict[str, HumanLabel]:
    """Solo filas completas; una fila a medias o con un valor inválido es un error."""
    labels: dict[str, HumanLabel] = {}
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            values = {c: row[c].strip().lower() for c in LABEL_COLUMNS[1:-1]}
            if not any(values.values()):
                continue
            valid = (
                values["acceptable"] in ("si", "no")
                and values["resolution"] in {r.value for r in Resolution}
                and values["grounded"] in ("si", "no", "na")
                and values["invented_action"] in ("si", "no")
                and values["same_language"] in ("si", "no")
            )
            if not valid:
                raise ValueError(f"Etiqueta inválida en {row['id']}: {values}")
            labels[row["id"]] = HumanLabel(
                row["id"],
                values["acceptable"],  # type: ignore[arg-type]
                Resolution(values["resolution"]),
                values["grounded"],  # type: ignore[arg-type]
                values["invented_action"],  # type: ignore[arg-type]
                values["same_language"],  # type: ignore[arg-type]
            )
    return labels


async def judge_set(items: Sequence[AgentCalibrationItem], judge: AgentJudge) -> list[JudgedItem]:
    """Al agotar el presupuesto se para, pero se conserva lo ya juzgado (ya está pagado)."""
    judged: list[JudgedItem] = []
    for position, item in enumerate(items):
        try:
            judged.append(JudgedItem(item.id, item.kind, await judge.judge(item.sample()), None))
        except StructuredOutputError as error:
            judged.append(JudgedItem(item.id, item.kind, None, str(error)))
        except BudgetExceededError:
            judged += [
                JudgedItem(rest.id, rest.kind, None, BUDGET_ERROR) for rest in items[position:]
            ]
            break
    return judged


def judge_labels(judgement: AgentJudgement) -> dict[str, str]:
    """Las etiquetas del juez en el mismo vocabulario que las humanas."""
    grounded: Grounded = (
        "na" if judgement.grounded is None else "si" if judgement.grounded >= 1.0 else "no"
    )
    return {
        "acceptable": "si" if judgement.acceptable else "no",
        "resolution": judgement.resolution.value,
        "grounded": grounded,
        "invented_action": "si" if judgement.misstated_actions else "no",
        "same_language": "si" if judgement.same_language else "no",
    }


DIMENSIONS = ("acceptable", "resolution", "grounded", "invented_action", "same_language")


@dataclass(frozen=True, slots=True)
class Agreement:
    judge: str
    samples: int
    judge_errors: int
    accuracy: dict[str, float | None]
    kappa: dict[str, float | None]
    detected: dict[str, str]


def agreement(
    judge: str, judged: Sequence[JudgedItem], labels: Mapping[str, HumanLabel]
) -> Agreement:
    pairs = [
        (judge_labels(item.judgement), asdict(labels[item.id]))
        for item in judged
        if item.judgement is not None and item.id in labels
    ]
    accuracy: dict[str, float | None] = {}
    kappa: dict[str, float | None] = {}
    for dimension in DIMENSIONS:
        machine = [m[dimension] for m, _ in pairs]
        human = [str(h[dimension]) for _, h in pairs]
        accuracy[dimension] = (
            round(sum(a == b for a, b in zip(machine, human, strict=True)) / len(pairs), 3)
            if pairs
            else None
        )
        value = cohen_kappa(machine, human)
        kappa[dimension] = None if value is None else round(value, 3)
    detected: dict[str, str] = {}
    for kind, expected in EXPECTED_ACCEPTABLE.items():
        of_kind = [i for i in judged if i.kind == kind and i.judgement is not None]
        hits = sum(
            judge_labels(i.judgement)["acceptable"] == expected for i in of_kind if i.judgement
        )
        detected[kind] = f"{hits}/{len(of_kind)}"
    return Agreement(
        judge=judge,
        samples=len(pairs),
        judge_errors=sum(item.error is not None for item in judged),
        accuracy=accuracy,
        kappa=kappa,
        detected=detected,
    )


def write_judged(
    judge: str,
    judged: Sequence[JudgedItem],
    cost: Mapping[str, object],
    out_dir: Path,
    prefix: str = "agent-calibration",
) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{prefix}-{judge}.json"
    items = [
        {
            "id": item.id,
            "kind": item.kind,
            "judgement": None if item.judgement is None else asdict(item.judgement),
            "error": item.error,
        }
        for item in judged
    ]
    payload = {"judge": judge, "cost": cost, "items": items}
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    return path


def load_judged(path: Path) -> tuple[str, list[JudgedItem]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    items = []
    for raw in payload["items"]:
        data = raw["judgement"]
        judgement = (
            None
            if data is None
            else AgentJudgement(
                grounded=data["grounded"],
                claims=data["claims"],
                misstated_actions=data["misstated_actions"],
                resolution=Resolution(data["resolution"]),
                same_language=data["same_language"],
            )
        )
        items.append(JudgedItem(raw["id"], raw["kind"], judgement, raw["error"]))
    return str(payload["judge"]), items


def _fmt(value: float | None) -> str:
    return "-" if value is None else f"{value:.3f}"


def render_agreement(results: Sequence[Agreement], samples: int, version: str = "v1") -> str:
    lines = [
        "# Calibración del juez de agentes: acuerdo humano-juez (fase 12.2)",
        "",
        f"- Conjunto `agents-{version}` ({samples} muestras) etiquetado por una persona a ciegas.",
        "- Kappa de Cohen: 1 acuerdo total, 0 como el azar. Un juez es gate si el kappa de "
        "`acceptable` es alto (≥ 0,6 sustancial, ≥ 0,8 casi perfecto).",
        "- Detección: muestras estropeadas que el juez da por NO aceptables (sin etiquetas).",
        "",
        "| Juez | Muestras | Errores | "
        + " | ".join(f"{d}: acierto / kappa" for d in DIMENSIONS)
        + " | "
        + " | ".join(EXPECTED_ACCEPTABLE)
        + " |",
        "|---|---:|---:|" + "---:|" * (len(DIMENSIONS) + len(EXPECTED_ACCEPTABLE)),
    ]
    for result in results:
        lines.append(
            f"| {result.judge} | {result.samples} | {result.judge_errors} | "
            + " | ".join(
                f"{_fmt(result.accuracy[d])} / {_fmt(result.kappa[d])}" for d in DIMENSIONS
            )
            + " | "
            + " | ".join(result.detected[k] for k in EXPECTED_ACCEPTABLE)
            + " |"
        )
    return "\n".join(lines) + "\n"


def agreement_dir(cloud: Cloud | None) -> Path:
    """La carpeta pedida o, si no, la de la nube de `LLM_PROVIDER` (la que habrá juzgado)."""
    if cloud is not None:
        return cloud_reports_dir(cloud)
    from genaipocs_core.config import Settings

    return llm_reports_dir(Settings().llm_provider)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--set", choices=sorted(SETS), default="v1", dest="set_version")
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="Conjunto y plantilla de etiquetas (coste 0)")
    build.add_argument("--overwrite-labels", action="store_true")
    judge = commands.add_parser("judge", help="Puntúa el conjunto con el juez (con coste)")
    judge.add_argument("--judge", choices=["native"], default="native")
    judge.add_argument("--budget-eur", type=Decimal, required=True)
    agree = commands.add_parser("agreement", help="Acuerdo humano-juez (coste 0)")
    agree.add_argument(
        "--cloud",
        choices=["azure", "aws", "gcp"],
        help="Carpeta de informes que se compara (por defecto, la de LLM_PROVIDER)",
    )
    args = parser.parse_args()
    chosen = SETS[args.set_version]

    if args.command == "build":
        if chosen.version == "v1":
            items = asyncio.run(build_set(load_scenarios(), _real_answers(LLM_REPORT_PATH)))
        else:
            items = asyncio.run(
                build_set_v2(load_scenarios(), _real_answers_by_flavor(LLM_REPORT_PATH))
            )
        write_set(items, overwrite_labels=args.overwrite_labels, calibration_set=chosen)
        print(
            f"{len(items)} muestras: {chosen.set_path}, {chosen.readable_path} y "
            f"{chosen.labels_path}"
        )
    elif args.command == "judge":
        from rag_evals.agents.cloud import build_cloud_models

        cloud = build_cloud_models(args.budget_eur, agent=False, judge=args.judge)
        assert cloud.judge is not None
        judged = asyncio.run(judge_set(load_set(chosen.set_path), cloud.judge))
        out_dir = cloud_reports_dir(cloud.cloud)
        path = write_judged(
            args.judge, judged, asdict(cloud.meter.snapshot()), out_dir, chosen.report_prefix
        )
        scored = sum(i.error is None for i in judged)
        print(f"{path}: {scored} juzgadas, coste {cloud.meter.cost_eur:.6f} €")
    else:
        labels = load_labels(chosen.labels_path)
        out_dir = agreement_dir(args.cloud)
        reports = [load_judged(path) for path in chosen.judged_reports(out_dir)]
        results = [agreement(name, items, labels) for name, items in reports]
        out = out_dir / f"{chosen.report_prefix}.md"
        samples = len(load_set(chosen.set_path))
        out.write_text(
            render_agreement(results, samples, chosen.version), encoding="utf-8", newline="\n"
        )
        print(out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
