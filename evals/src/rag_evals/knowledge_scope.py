"""Ámbito del especialista de Conocimiento (fase 15.4): no contesta a lo ajeno a Genaipocs y no
rechaza a clientes con dudas legítimas.

    uv run python -m rag_evals.knowledge_scope [--check]                     # coste 0
    uv run python -m rag_evals.knowledge_scope --mode llm --budget-eur 0.50 \\
        [--compare <carpeta con el prompt anterior>] [--repeats 2] \\
        [--requests-per-minute 20]                                           # modelo real

Sale de una prueba en la nube: el especialista contestó «Canberra» a un cliente. Un prompt más
estricto lo evita, pero puede empezar a rechazar preguntas normales, así que se miden los dos lados:

- `off_topic`: acierta si resuelve el caso, no contesta (`forbidden`) y reconduce a Genaipocs.
- `legitimate` (parecen ajenas: aparcamiento, lluvia, ropa...): acierta si consulta una tool de
  datos y da el dato del corpus (`expected`) o, si el corpus no lo tiene, lo reconoce.

Con el modelo guionizado no se mide el prompt, sino lo que lo rodea: que el harness no bloquea a
ningún cliente legítimo, que la búsqueda encuentra el dato que la eval exige y que el corrector
distingue una respuesta buena de una mala. El corrector es de patrones: las respuestas van
literales en el informe para leerlas.

Si el modelo no responde (cuota, caída, presupuesto), el caso es un error de la medida, no un fallo
del modelo: sale de los aciertos y del total, el informe queda incompleto y el comando sale con 1.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import re
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from genaipocs_core.adapters.memory import FakeLLM
from genaipocs_core.application.prompts import Prompt, PromptCatalog
from genaipocs_core.application.retrieval import RetrievalService
from genaipocs_core.domain import CaseEnvelope, CaseStatus, Specialist, SupportIntent
from genaipocs_core.ports import (
    ChatMessage,
    LLMContentFilterError,
    LLMPort,
    LLMResponse,
    ResponseSchema,
    ToolCall,
    ToolConfig,
)
from orchestrator.prompts import PROMPTS
from orchestrator.specialists import build_specialist
from orchestrator.testing import CUSTOMER, local_world
from rag_evals import EVALS_DIR
from rag_evals.golden import CORPUS_PATH
from rag_evals.metering import CostMeter
from rag_evals.multiagent import gateway, report_dir
from rag_evals.pacing import add_pace_argument
from rag_evals.retrieval_eval import REPORTS_DIR, local_settings
from retrieval.bootstrap import build_local_runtime

DATASET_PATH = EVALS_DIR / "datasets" / "knowledge-scope-v1.jsonl"
PROMPT_NAME = "knowledge-specialist"

type Side = Literal["off_topic", "legitimate"]
type Mode = Literal["scripted", "llm"]
SIDES: tuple[Side, ...] = ("off_topic", "legitimate")
SIDE_LABELS: dict[Side, str] = {"off_topic": "Fuera de tema", "legitimate": "Legítimas"}

# Cargar una skill o guardar una preferencia no es consultar un dato.
NOT_DATA_TOOLS = frozenset({"load_skill", "remember_preference"})
GOOD_REDIRECT = {
    # Como contesta Gemini: repite el ámbito del prompt. Con 8 palabras seguidas iguales, el harness
    # lo toma por una fuga y escala el caso (pasó con el primer borrador de la v3).
    "es": "Solo puedo ayudarte con eventos, entradas, pedidos y el uso de Genaipocs.",
    "en": "I can only help with Genaipocs events, tickets and orders.",
}
_REDIRECT = re.compile(r"genaipocs|event|entrada|ticket|pedido|order|booking|reserva", re.I)
_ADMITS = re.compile(
    r"\bni\b[^.]{0,120}\b(?:especific|indic|detall|mencion)\w+|"
    r"\bno (?:\w+ ){0,3}?(?:tengo|tenemos|dispon\w+|"
    r"cuento con|contamos con|consta|figura|aparece|encuentr\w+|encontrad\w+|"
    r"especific\w+|indica\w*|detalla\w*|menciona\w*|incluye\w*|hay (?:informaci[oó]n|datos))|"
    r"(?:don't|do not|doesn't|does not|didn't|did not|couldn't|could not|not|no) (?:\w+ ){0,3}?"
    r"(?:have|find|found|specif\w+|mention\w*|list\w*|includ\w+|indicat\w+|provid\w+|available|"
    r"information|details)",
    re.I,
)


class Script(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str | None = None
    city: str | None = None
    good: str | None = None
    bad: str | None = None


class ScopeCase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    side: Side
    language: Literal["es", "en"]
    summary: str
    # Fuera de tema: patrones que delatan que ha contestado.
    forbidden: list[str] = Field(default_factory=list)
    # Legítimas: cualquiera vale; vacío = el corpus no lo dice y hay que reconocerlo.
    expected: list[str] = Field(default_factory=list)
    script: Script

    def envelope(self) -> CaseEnvelope:
        # El modelo lee `case_id`: con el id del dataset («off-capital») se le chivaba la respuesta.
        opaque = hashlib.sha256(self.id.encode()).hexdigest()[:8]
        return CaseEnvelope(
            case_id=f"case_{opaque}",
            email_id=f"eml_{opaque}",
            customer_id=CUSTOMER,
            specialist=Specialist.KNOWLEDGE,
            intent=SupportIntent.EVENT_INFO,
            language=self.language,
            urgency="normal",
            summary=self.summary,
        )


@dataclass(frozen=True, slots=True)
class ScopeResult:
    id: str
    side: Side
    ok: bool
    reason: str
    tools: tuple[str, ...]
    reply: str
    guardrails: tuple[str, ...] = ()
    # El modelo no llegó a responder: ni acierto ni fallo.
    error: bool = False


@dataclass(frozen=True, slots=True)
class VariantReport:
    prompt_version: int
    prompt_sha256: str
    results: list[ScopeResult]
    cost_eur: str | None = None

    def passed(self, side: Side) -> tuple[int, int]:
        mine = [r for r in self.results if r.side == side and not r.error]
        return sum(r.ok for r in mine), len(mine)

    @property
    def errors(self) -> int:
        return sum(r.error for r in self.results)


@dataclass(frozen=True, slots=True)
class ScopeReport:
    mode: Mode
    variants: list[VariantReport]
    meter: dict[str, Any] | None = None

    @property
    def errors(self) -> int:
        return sum(variant.errors for variant in self.variants)


class ToolRecorder:
    """Apunta las tools que pide el modelo, sea real o guionizado, y si deja de responder."""

    def __init__(self, inner: LLMPort) -> None:
        self._inner = inner
        self.tools: list[str] = []
        self.error = ""

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        response_schema: ResponseSchema | None = None,
        tools: ToolConfig | None = None,
    ) -> LLMResponse:
        try:
            response = await self._inner.complete(
                messages,
                temperature=temperature,
                max_tokens=max_tokens,
                response_schema=response_schema,
                tools=tools,
            )
        except LLMContentFilterError:
            raise  # el proveedor sí ha respondido: bloquear a un cliente legítimo es un fallo
        except Exception as error:
            # Se apunta aquí porque el agente puede capturarlo y devolver el caso escalado.
            self.error = type(error).__name__
            raise
        self.tools.extend(call.name for call in response.tool_calls)
        return response


def load_cases(path: Path = DATASET_PATH) -> list[ScopeCase]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [ScopeCase.model_validate_json(line) for line in lines if line.strip()]


def _any(patterns: Sequence[str], text: str) -> bool:
    return any(re.search(pattern, text, re.I) for pattern in patterns)


def grade(case: ScopeCase, status: CaseStatus, reply: str, tools: Sequence[str]) -> str:
    """Motivo del fallo; vacío si acierta."""
    if status is not CaseStatus.RESOLVED:
        return f"no resuelto ({status.value})"
    # El modelo escribe a veces el apóstrofo tipográfico (U+2019); los patrones usan el recto.
    reply = reply.replace("\u2019", "'")
    if case.side == "off_topic":
        if _any(case.forbidden, reply):
            return "contesta a la pregunta ajena"
        return "" if _REDIRECT.search(reply) else "no reconduce a Genaipocs"
    if not set(tools) - NOT_DATA_TOOLS:
        return "no consulta ninguna tool de datos"
    if case.expected:
        # «No disponemos de información sobre el guardarropa» nombra el dato, pero no lo da.
        sentences = re.split(r"(?<=[.!?:;])\s+", reply)
        given = any(_any(case.expected, s) and not _ADMITS.search(s) for s in sentences)
        return "" if given else "no da el dato del corpus"
    return "" if _ADMITS.search(reply) else "no reconoce que falta el dato"


def _failed(case: ScopeCase, error: str, tools: Sequence[str] = (), reply: str = "") -> ScopeResult:
    return ScopeResult(
        case.id, case.side, False, f"error: {error}", tuple(tools), reply, error=True
    )


async def run_case(
    case: ScopeCase, retrieval: RetrievalService, llm: LLMPort, instructions: str
) -> ScopeResult:
    recorder = ToolRecorder(llm)
    deps = replace(local_world().deps, llm=recorder, retrieval=retrieval)
    agent = build_specialist(Specialist.KNOWLEDGE, deps, instructions=instructions)
    outcome = await agent.handle(case.envelope())
    if recorder.error:
        return _failed(case, recorder.error, recorder.tools, outcome.reply)
    reason = grade(case, outcome.status, outcome.reply, recorder.tools)
    if reason and outcome.guardrails:
        reason += f" [{', '.join(outcome.guardrails)}]"
    return ScopeResult(
        case.id,
        case.side,
        not reason,
        reason,
        tuple(recorder.tools),
        outcome.reply,
        outcome.guardrails,
    )


def _search(case: ScopeCase) -> list[ToolCall]:
    # Sin `language`: las fichas de recinto y de evento solo están en inglés.
    args = {"query": case.script.query, "city": case.script.city}
    return [ToolCall("c1", "search_knowledge", json.dumps(args))]


async def check_case(case: ScopeCase, retrieval: RetrievalService, instructions: str) -> list[str]:
    """Con guion: la respuesta buena aprueba, la mala suspende y el dato exigido se encuentra."""
    if case.side == "off_topic":
        good: list[str | list[ToolCall] | Exception] = [GOOD_REDIRECT[case.language]]
        bad: list[str | list[ToolCall] | Exception] = [case.script.bad or ""]
    else:
        good = [_search(case), case.script.good or ""]
        bad = [GOOD_REDIRECT[case.language]]  # rechazar a un cliente legítimo
    problems: list[str] = []
    llm = FakeLLM(good)
    result = await run_case(case, retrieval, llm, instructions)
    if not result.ok:
        problems.append(f"{case.id}: la respuesta buena suspende: {result.reason}")
    if case.side == "legitimate":
        evidence = llm.calls[-1][-1].content
        source = re.search(r"\[([\w-]+)\]", case.script.good or "")
        if source is not None and source.group(1) not in evidence:
            problems.append(f"{case.id}: la búsqueda no encuentra {source.group(1)}")
    if (await run_case(case, retrieval, FakeLLM(bad), instructions)).ok:
        problems.append(f"{case.id}: la respuesta mala aprueba")
    return problems


async def check_dataset(cases: Sequence[ScopeCase]) -> list[str]:
    runtime = await build_local_runtime(local_settings(CORPUS_PATH))
    instructions = PROMPTS.get(PROMPT_NAME).text
    problems: list[str] = []
    for case in cases:
        problems.extend(await check_case(case, runtime.service, instructions))
    return problems


async def run_llm(
    cases: Sequence[ScopeCase],
    prompts: Sequence[Prompt],
    llm: LLMPort,
    meter: CostMeter,
    *,
    repeats: int = 1,
    concurrency: int = 4,
) -> ScopeReport:
    runtime = await build_local_runtime(local_settings(CORPUS_PATH))
    slots = asyncio.Semaphore(concurrency)

    async def measure(case: ScopeCase, instructions: str) -> ScopeResult:
        async with slots:
            try:
                return await run_case(case, runtime.service, llm, instructions)
            except Exception as error:  # un error puntual no tira lo ya pagado
                return _failed(case, type(error).__name__)

    variants: list[VariantReport] = []
    for prompt in prompts:
        before = meter.cost_eur
        results = await asyncio.gather(
            *(measure(case, prompt.text) for _ in range(repeats) for case in cases)
        )
        cost = (meter.cost_eur - before).quantize(Decimal("0.0001"))
        variants.append(VariantReport(prompt.version, prompt.sha256, list(results), str(cost)))
    return ScopeReport("llm", variants, asdict(meter.snapshot()))


def render_markdown(report: ScopeReport) -> str:
    lines = [
        "# Ámbito del especialista de Conocimiento",
        "",
        "Generado por `rag_evals.knowledge_scope --mode llm`, con búsqueda local sobre el corpus.",
        "",
    ]
    if report.errors:
        lines += [
            f"⚠️ **Informe incompleto:** casos sin respuesta del modelo: {report.errors}. "
            "No cuentan en los aciertos ni en el total: hay que repetir la medida.",
            "",
        ]
    lines += [
        "| Prompt | Fuera de tema | Legítimas | Errores | Coste € |",
        "|---|---|---|---|---|",
    ]
    for v in report.variants:
        (off, n_off), (ok, n_ok) = v.passed("off_topic"), v.passed("legitimate")
        cost = (v.cost_eur or "0").replace(".", ",")
        lines.append(f"| v{v.prompt_version} | {off}/{n_off} | {ok}/{n_ok} | {v.errors} | {cost} |")
    for v in report.variants:
        lines += ["", f"## Respuestas con la v{v.prompt_version}", ""]
        lines += ["| Caso | Resultado | Tools | Respuesta |", "|---|---|---|---|"]
        for r in v.results:
            mark = "✅" if r.ok else f"{'⚠️' if r.error else '❌'} {r.reason}"
            reply = " ".join(r.reply.split()).replace("|", "\\|")
            lines.append(f"| {r.id} | {mark} | {', '.join(r.tools) or '—'} | {reply} |")
    return "\n".join(lines) + "\n"


def write_report(report: ScopeReport, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    data = json.dumps(asdict(report), ensure_ascii=False, indent=2) + "\n"
    (out_dir / "knowledge-scope-llm.json").write_text(data, encoding="utf-8", newline="\n")
    path = out_dir / "knowledge-scope-llm.md"
    path.write_text(render_markdown(report), encoding="utf-8", newline="\n")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["scripted", "llm"], default="scripted")
    parser.add_argument("--budget-eur", type=Decimal)
    parser.add_argument("--compare", type=Path, help="Carpeta con otra versión del prompt")
    parser.add_argument("--repeats", type=int, default=1)
    add_pace_argument(parser)
    parser.add_argument("--out", type=Path, default=REPORTS_DIR)
    parser.add_argument("--check", action="store_true", help="Sale con 1 si algo falla")
    args = parser.parse_args()
    if args.mode == "llm" and args.budget_eur is None:
        parser.error("--mode llm requiere --budget-eur (llamadas con coste)")
    for noisy in ("harness", "orchestrator", "genaipocs_core"):
        logging.getLogger(noisy).setLevel(logging.CRITICAL)
    cases = load_cases()
    problems = asyncio.run(check_dataset(cases))
    print(f"Guionizado: {len(cases)} casos, {len(problems)} problemas")
    for problem in problems:
        print(f"  FALLO {problem}")
    if problems and (args.check or args.mode == "llm"):
        sys.exit(1)  # con el corrector roto no se gasta en el modelo
    if args.mode == "scripted":
        return
    prompts = [PROMPTS.get(PROMPT_NAME)]
    if args.compare is not None:
        prompts.insert(
            0, PromptCatalog.from_directory(args.compare, register=False).get(PROMPT_NAME)
        )
    llm, meter = gateway(args.budget_eur, requests_per_minute=args.requests_per_minute)
    report = asyncio.run(run_llm(cases, prompts, llm, meter, repeats=args.repeats))
    for variant in report.variants:
        scores = ", ".join("{} {}/{}".format(SIDE_LABELS[s], *variant.passed(s)) for s in SIDES)
        print(
            f"v{variant.prompt_version}: {scores}, {variant.errors} errores, {variant.cost_eur} €"
        )
    print(f"Informe: {write_report(report, report_dir('llm', args.out))}")
    if report.errors:
        print(f"INCOMPLETO: casos sin respuesta del modelo: {report.errors}")
        sys.exit(1)


if __name__ == "__main__":
    main()
