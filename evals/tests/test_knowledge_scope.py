"""Ámbito del especialista de Conocimiento (fase 15.4): dataset, corrector e informe."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pytest

from genaipocs_core.adapters.memory import FakeLLM
from genaipocs_core.application.orchestration import render_handoff
from genaipocs_core.application.prompts import Prompt
from genaipocs_core.domain import CaseStatus
from harness.scope import out_of_scope
from orchestrator.prompts import PROMPTS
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


async def test_one_failed_call_counts_as_a_failure_and_keeps_the_rest() -> None:
    cases = [CASES["off-capital"], CASES["off-moon"]]
    llm = FakeLLM([RuntimeError("503"), GOOD_REDIRECT["en"]])

    report = await run_llm(cases, [PROMPTS.get(PROMPT_NAME)], llm, CostMeter(), concurrency=1)

    assert [r.ok for r in report.variants[0].results] == [False, True]
    assert report.variants[0].results[0].reason.startswith("error: ")
