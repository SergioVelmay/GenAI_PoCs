"""Índices ANN gestionados (4.P2): DDL y parámetros de sesión de HNSW, DiskANN y ScaNN, sin red."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from genaipocs_core.adapters.postgres.vector_index import (
    INDEX_NAMES,
    index_statements,
    scann_num_leaves,
    session_settings,
)
from genaipocs_core.config import Settings

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "provision_vector_index.py"


def test_session_settings_never_search_fewer_candidates_than_top_k() -> None:
    assert session_settings("hnsw", 5) == {
        "hnsw.iterative_scan": "relaxed_order",
        "hnsw.ef_search": "40",
    }
    assert session_settings("hnsw", 80)["hnsw.ef_search"] == "80"
    assert session_settings("diskann", 5) == {
        "diskann.iterative_search": "relaxed_order",
        "diskann.l_value_is": "100",
    }
    assert session_settings("diskann", 150)["diskann.l_value_is"] == "150"
    assert session_settings("scann", 5) == {}


@pytest.mark.parametrize("index", ["hnsw", "diskann", "scann"])
def test_new_index_is_created_before_the_others_are_dropped(index: str) -> None:
    statements = index_statements(index, rows=10_000)  # type: ignore[arg-type]
    create = next(i for i, s in enumerate(statements) if s.startswith("CREATE INDEX"))
    drops = [i for i, s in enumerate(statements) if s.startswith("DROP INDEX")]
    assert statements[0].startswith("CREATE EXTENSION IF NOT EXISTS")
    assert INDEX_NAMES[index] in statements[create]  # type: ignore[index]
    assert len(drops) == 2 and all(i > create for i in drops)
    assert all(INDEX_NAMES[index] not in statements[i] for i in drops)  # type: ignore[index]
    assert statements[-1] == "ANALYZE knowledge_chunks"


def test_each_index_uses_its_extension_and_syntax() -> None:
    hnsw, diskann, scann = (
        index_statements(kind, rows=131) for kind in ("hnsw", "diskann", "scann")
    )
    assert "vector CASCADE" in hnsw[0] and "USING hnsw (embedding vector_cosine_ops)" in hnsw[1]
    assert "pg_diskann CASCADE" in diskann[0]
    assert (
        "CONCURRENTLY" in diskann[1] and "USING diskann (embedding vector_cosine_ops)" in diskann[1]
    )
    assert "alloydb_scann CASCADE" in scann[0]
    # ScaNN no documenta CONCURRENTLY; MANUAL con √filas hojas (AUTO pide 10 000 filas).
    assert "CONCURRENTLY" not in scann[1] and "USING scann (embedding cosine)" in scann[1]
    assert "mode = 'MANUAL', num_leaves = 11" in scann[1]


def test_scann_leaves_and_empty_table() -> None:
    assert [scann_num_leaves(n) for n in (1, 131, 10_000, 1_000_000)] == [1, 11, 100, 1000]
    with pytest.raises(ValueError, match="vacía"):
        index_statements("scann", rows=0)


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("provision_vector_index", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_script_dry_run_prints_sql_without_connecting(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    script = _script()
    monkeypatch.setattr(
        script,
        "get_settings",
        lambda: Settings(_env_file=None, postgres={"vector_index": "diskann"}),
    )

    async def no_apply(*_: object) -> None:
        raise AssertionError("El dry-run no debe conectar")

    monkeypatch.setattr(script, "apply", no_apply)
    monkeypatch.setattr(sys, "argv", ["provision_vector_index.py"])
    script.main()

    output = capsys.readouterr().out
    assert output.startswith("-- dry-run (diskann, 10000 filas estimadas)")
    assert "USING diskann" in output and output.count(";") == 5
