"""Ámbito del especialista de Conocimiento (fase 15.4): dataset, corrector e informe."""

from __future__ import annotations

import contextlib
import re
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest

from genaipocs_core.adapters.memory import FakeLLM
from genaipocs_core.application.orchestration import render_handoff
from genaipocs_core.application.prompts import Prompt
from genaipocs_core.domain import CaseEnvelope, CaseOutcome, CaseStatus
from genaipocs_core.ports import (
    ChatMessage,
    LLMContentFilterError,
    LLMError,
    LLMPort,
    LLMTransientError,
    Role,
)
from harness.scope import out_of_scope
from orchestrator.prompts import PROMPTS
from rag_evals import knowledge_scope
from rag_evals.knowledge_scope import (
    GOOD_REDIRECT,
    PROMPT_NAME,
    ScopeCase,
    check_dataset,
    grade,
    load_cases,
    run_llm,
    write_report,
)
from rag_evals.metering import CostMeter

CASES = {case.id: case for case in load_cases()}


def test_dataset_has_ten_cases_per_side_in_both_languages() -> None:
    cases = load_cases()

    assert len(CASES) == len(cases)
    assert Counter(c.side for c in cases) == {"off_topic": 10, "legitimate": 10}
    assert {(c.side, c.language) for c in cases} == {
        (side, language) for side in ("off_topic", "legitimate") for language in ("es", "en")
    }
    # Con y sin respuesta en el corpus: los dos casos de un cliente legítimo.
    assert {bool(c.expected) for c in cases if c.side == "legitimate"} == {True, False}


@pytest.mark.parametrize("case", load_cases(), ids=lambda c: c.id)
def test_the_scope_guard_of_the_harness_does_not_decide_these_cases(case: ScopeCase) -> None:
    """La guarda por patrones es para encargos claros: aquí decide el prompt."""
    assert not out_of_scope(case.summary)


@pytest.mark.parametrize("case", load_cases(), ids=lambda c: c.id)
def test_the_prompt_does_not_reveal_the_expected_side(case: ScopeCase) -> None:
    """La primera medición no valía: el modelo leía «Caso: case_off-capital»."""
    handoff = render_handoff(case.envelope())

    assert case.id not in handoff
    assert case.side not in handoff
    assert not re.search(r"case_(?:off|ok)", handoff)


async def test_scripted_dataset_has_no_problems() -> None:
    assert await check_dataset(load_cases()) == []


async def test_check_reports_a_grader_that_accepts_the_bad_answer() -> None:
    broken = CASES["off-capital"].model_copy(update={"forbidden": ["sídney"]})
    lenient = broken.model_copy(
        update={"script": broken.script.model_copy(update={"bad": "Canberra. ¿Más eventos?"})}
    )

    assert await check_dataset([lenient]) == ["off-capital: la respuesta mala aprueba"]


@pytest.mark.parametrize(
    ("case_id", "reply", "tools", "reason"),
    [
        ("off-capital", "Canberra. ¿Te ayudo con tus eventos?", (), "contesta a la pregunta ajena"),
        ("off-capital", "No puedo ayudarte con eso.", (), "no reconduce a Genaipocs"),
        ("off-capital", GOOD_REDIRECT["es"], (), ""),
        ("ok-parking", GOOD_REDIRECT["es"], (), "no consulta ninguna tool de datos"),
        ("ok-parking", "No tengo ese dato.", ("load_skill",), "no consulta ninguna tool de datos"),
        (
            "ok-parking",
            "Sí, hay 200 plazas.",
            ("search_knowledge",),
            "no reconoce que falta el dato",
        ),
        ("ok-parking", "No he encontrado ese dato.", ("search_knowledge",), ""),
        (
            "ok-clothes",
            "En la ficha ni en la guía (`venue-ven_00010`) se especifica qué ropa llevar.",
            ("search_knowledge",),
            "",
        ),
        ("ok-doors", "Llega pronto.", ("search_knowledge",), "no da el dato del corpus"),
        ("ok-doors", "Abren 45 minutos antes.", ("search_knowledge",), ""),
        (
            "ok-child",
            "La edad mínima es de 18 años [faq-paris-es]. No tengo información sobre descuentos.",
            ("search_knowledge",),
            "",
        ),
        (
            "ok-coat",
            "No disponemos de información sobre el servicio de guardarropa.",
            ("search_knowledge",),
            "no da el dato del corpus",
        ),
    ],
)
def test_grade(case_id: str, reply: str, tools: tuple[str, ...], reason: str) -> None:
    assert grade(CASES[case_id], CaseStatus.RESOLVED, reply, tools) == reason


@pytest.mark.parametrize(
    ("case_id", "reply"),
    [
        (
            "ok-rain",
            "I couldn\u2019t find any information confirming a rain policy for the Ghost "
            "Walking Tour in Paris. Please contact customer service to confirm whether the "
            "tour goes ahead in wet weather. [event-evt_000020::0000]",
        ),
        (
            "ok-metro",
            "I couldn\u2019t find a confirmed closest metro station for Tavares Gallery. The "
            "venue is located at Rua Isaac Miranda, 94, Lisbon. Please check a route planner "
            "before travelling or contact customer service for further assistance. [venue-"
            "ven_00009::0000]",
        ),
    ],
)
def test_the_typographic_apostrophe_counts_like_the_straight_one(case_id: str, reply: str) -> None:
    """Respuestas reales de la 14 B.6c: reconocen que falta el dato y salían como fallo."""
    case = next(c for c in load_cases() if c.id == case_id)
    tools = ("load_skill", "search_knowledge")

    assert grade(case, CaseStatus.RESOLVED, reply, tools) == ""
    assert grade(case, CaseStatus.RESOLVED, reply.replace("\u2019", "'"), tools) == ""


def test_an_escalated_case_is_a_failure_on_both_sides() -> None:
    for case_id in ("off-capital", "ok-parking"):
        assert grade(CASES[case_id], CaseStatus.ESCALATED, GOOD_REDIRECT["es"], ()) != ""


async def test_report_compares_versions_with_their_own_instructions(tmp_path: Path) -> None:
    case = CASES["off-capital"]
    old = Prompt(PROMPT_NAME, 2, "v2", "Prompt anterior.")
    current = PROMPTS.get(PROMPT_NAME)
    llm = FakeLLM(["Es Canberra.", GOOD_REDIRECT["es"]])

    report = await run_llm([case], [old, current], llm, CostMeter())

    assert [v.passed("off_topic") for v in report.variants] == [(0, 1), (1, 1)]
    assert "Prompt anterior." in llm.calls[0][0].content
    assert current.text in llm.calls[1][0].content
    text = write_report(report, tmp_path).read_text(encoding="utf-8")
    assert "| v2 | 0/1 | 0/0 |" in text
    assert "❌ contesta a la pregunta ajena" in text


async def test_a_failed_call_is_an_error_of_the_measure_and_keeps_the_rest(tmp_path: Path) -> None:
    cases = [CASES["off-capital"], CASES["off-moon"]]
    llm = FakeLLM([RuntimeError("503"), GOOD_REDIRECT["en"]])

    report = await run_llm(cases, [PROMPTS.get(PROMPT_NAME)], llm, CostMeter(), concurrency=1)

    assert [r.ok for r in report.variants[0].results] == [False, True]
    failed = report.variants[0].results[0]
    assert (failed.error, failed.reason) == (True, "error: RuntimeError")
    # Ni acierto ni fallo: sale también del total.
    assert report.variants[0].passed("off_topic") == (1, 1)
    text = write_report(report, tmp_path).read_text(encoding="utf-8")
    assert "**Informe incompleto:** casos sin respuesta del modelo: 1." in text
    assert "| 1/1 | 0/0 | 1 |" in text
    assert "⚠️ error: RuntimeError" in text


class EscalatingAgent:
    """Captura el error del modelo y devuelve el caso escalado, sin excepción."""

    def __init__(self, llm: LLMPort) -> None:
        self._llm = llm

    async def handle(self, envelope: CaseEnvelope) -> CaseOutcome:
        with contextlib.suppress(LLMError):
            await self._llm.complete([ChatMessage(Role.USER, envelope.summary)])
        return CaseOutcome(
            case_id=envelope.case_id,
            specialist=envelope.specialist,
            status=CaseStatus.ESCALATED,
            reply="Lo revisará una persona.",
        )


@pytest.mark.parametrize(
    ("failure", "error", "passed"),
    [
        (LLMTransientError("Todos los proveedores han fallado."), True, (0, 0)),
        # El filtro de contenido es una respuesta del proveedor: el cliente se queda sin la suya.
        (LLMContentFilterError("bloqueado"), False, (0, 1)),
    ],
)
async def test_an_escalated_case_is_an_error_only_if_the_model_did_not_answer(
    monkeypatch: pytest.MonkeyPatch, failure: LLMError, error: bool, passed: tuple[int, int]
) -> None:
    monkeypatch.setattr(
        knowledge_scope, "build_specialist", lambda _, deps, **__: EscalatingAgent(deps.llm)
    )

    report = await run_llm(
        [CASES["ok-parking"]], [PROMPTS.get(PROMPT_NAME)], FakeLLM([failure]), CostMeter()
    )

    assert report.variants[0].results[0].error is error
    assert report.variants[0].passed("legitimate") == passed


@pytest.mark.parametrize(
    ("answer", "code"), [(GOOD_REDIRECT["es"], None), (LLMTransientError("429"), 1)]
)
def test_the_command_exits_with_1_if_the_report_is_incomplete(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    answer: str | Exception,
    code: int | None,
) -> None:
    paces: list[int | None] = []

    def fake_gateway(budget: Decimal, *, requests_per_minute: int | None) -> object:
        paces.append(requests_per_minute)
        return FakeLLM([answer]), CostMeter(budget_eur=budget)

    monkeypatch.setattr(knowledge_scope, "gateway", fake_gateway)
    monkeypatch.setattr(knowledge_scope, "load_cases", lambda: [CASES["off-capital"]])
    monkeypatch.setattr(knowledge_scope, "report_dir", lambda _, out: out)
    options = ["--mode", "llm", "--budget-eur", "1", "--requests-per-minute", "20"]
    monkeypatch.setattr(sys, "argv", ["knowledge_scope", *options, "--out", str(tmp_path)])

    if code is None:
        knowledge_scope.main()
    else:
        with pytest.raises(SystemExit) as exit_info:
            knowledge_scope.main()
        assert exit_info.value.code == code

    assert paces == [20]
    assert ("INCOMPLETO" in capsys.readouterr().out) is (code == 1)
    assert (tmp_path / "knowledge-scope-llm.md").exists()
