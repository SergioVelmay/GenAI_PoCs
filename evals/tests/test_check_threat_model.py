"""`scripts/check_threat_model.py`: ninguna fila del modelo de amenazas apunta al vacío (S.1)."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_threat_model.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_threat_model", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # las dataclasses buscan su módulo aquí
    spec.loader.exec_module(module)
    return module


checker = _load()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    tests = tmp_path / "packages" / "harness" / "tests"
    tests.mkdir(parents=True)
    (tests / "test_guard.py").write_text(
        "def test_blocks_injection() -> None: ...\n"
        "async def test_blocks_async() -> None: ...\n"
        "class TestGroup: ...\n",
        encoding="utf-8",
    )
    (tmp_path / "docs").mkdir()
    (tmp_path / "evals" / "reports").mkdir(parents=True)
    (tmp_path / "evals" / "reports" / "attacks.md").write_text("# informe\n", encoding="utf-8")
    (tmp_path / "uv.lock").write_text("", encoding="utf-8")
    return tmp_path


def _doc(repo: Path, *rows: str) -> Path:
    doc = repo / "docs" / "modelo.md"
    header = "| Amenaza | Prueba |\n|---|---|\n"
    doc.write_text(header + "\n".join(rows) + "\n", encoding="utf-8")
    return doc


def _reasons(repo: Path, *rows: str) -> list[str]:
    problems, _ = checker.check(_doc(repo, *rows), root=repo)
    return [f"{p.reference}: {p.reason}" for p in problems]


def test_existing_files_tests_classes_and_reports_pass(repo: Path) -> None:
    problems, checked = checker.check(
        _doc(
            repo,
            "| LLM01 | `packages/harness/tests/test_guard.py::test_blocks_injection` |",
            "| LLM01 | `packages/harness/tests/test_guard.py::test_blocks_async` |",
            "| LLM01 | `packages/harness/tests/test_guard.py::TestGroup` |",
            "| LLM04 | `uv.lock`, `packages/harness/` "
            "y [informe](../evals/reports/attacks.md#resumen) |",
        ),
        root=repo,
    )
    assert problems == []
    assert checked == 6


def test_a_renamed_test_or_a_missing_file_fails(repo: Path) -> None:
    assert _reasons(
        repo,
        "| LLM01 | `packages/harness/tests/test_guard.py::test_renamed` |",
        "| LLM02 | `packages/harness/tests/test_gone.py` |",
        "| LLM06 | [informe](../evals/reports/load.md) |",
    ) == [
        "packages/harness/tests/test_guard.py::test_renamed: no define `test_renamed`",
        "packages/harness/tests/test_gone.py: no existe",
        "../evals/reports/load.md: no existe (enlace relativo al doc)",
    ]


def test_a_test_name_only_matches_a_whole_definition(repo: Path) -> None:
    assert _reasons(repo, "| LLM01 | `packages/harness/tests/test_guard.py::test_blocks` |") == [
        "packages/harness/tests/test_guard.py::test_blocks: no define `test_blocks`"
    ]


def test_wildcards_and_line_numbers_cannot_be_checked_so_they_fail(repo: Path) -> None:
    reasons = _reasons(
        repo,
        "| LLM02 | `packages/harness/src/harness/pii*.py` |",
        "| LLM02 | `packages/harness/{a,b}.py` |",
        "| LLM02 | `packages/harness/tests/test_guard.py:12` |",
    )
    assert len(reasons) == 3
    assert all("no es una ruta comprobable" in reason for reason in reasons)


def test_only_table_rows_and_path_like_spans_are_checked(repo: Path) -> None:
    doc = _doc(
        repo,
        "| LLM10 | `--budget-eur`, `RS256`, `COSTS__EUR_PER_USD` y [web](https://owasp.org) |",
        "| LLM01 | la puerta pública `/ask` y `/ask/stream` (rutas HTTP, no ficheros) |",
    )
    with doc.open("a", encoding="utf-8") as text:
        text.write("\nTexto fuera de tabla con `packages/no/existe.py`.\n")
    problems, checked = checker.check(doc, root=repo)
    assert problems == []
    assert checked == 1  # solo el enlace externo, que no se comprueba


def test_the_repo_threat_model_has_no_dangling_references() -> None:
    for doc in checker.DEFAULT_DOCS:
        problems, checked = checker.check(checker.ROOT / doc)
        assert checked > 0
        assert problems == []
