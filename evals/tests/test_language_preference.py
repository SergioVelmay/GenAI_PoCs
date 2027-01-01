"""Idioma como preferencia en `search_knowledge` (fase 15.4), con `hashing` y sin coste."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from pathlib import Path

from rag_evals.language_preference import (
    GROUPS,
    STRATEGIES,
    check,
    group_of,
    run_eval,
    spanish_items,
    write_report,
)
from rag_evals.semantic_cache import build_embeddings


def test_the_golden_covers_both_sides_in_spanish() -> None:
    assert Counter(group_of(item) for item in spanish_items()) == dict(
        zip(GROUPS, (19, 30, 8), strict=True)
    )


async def test_preference_finds_english_only_documents_without_losing_the_rest(
    tmp_path: Path,
) -> None:
    report = await run_eval(["native"], build_embeddings("hashing"), backend="hashing", cost=None)

    assert len(report.rows) == len(STRATEGIES) * len(GROUPS)
    assert check(report) == []
    assert all(row.hits_filter == 0 for row in report.rows if row.group == GROUPS[0])
    text = write_report(report, tmp_path).read_text(encoding="utf-8")
    assert "| native | hybrid | solo en inglés | 0/19 | 19/19 ✅ |" in text

    # Un acierto perdido lo bloquea.
    worse = replace(report.rows[1], hits_preference=report.rows[1].hits_filter - 1, lost=["x"])
    assert check(replace(report, rows=[worse])) != []
