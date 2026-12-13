"""Runner de «levantar de nuevo» (14 A.10): `scripts/rehydrate.py`, sin nube ni procesos reales."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "rehydrate.py"
RUNBOOK = REPO / "infra" / "runbooks" / "azure-rehydrate.yaml"


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("rehydrate", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


rehydrate = _script()


class FakeProcess:
    def __init__(self) -> None:
        self.terminated = False

    def terminate(self) -> None:
        self.terminated = True


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def test_the_azure_runbook_is_valid_and_ordered() -> None:
    steps = rehydrate.load_runbook(RUNBOOK)
    kinds = [s.kind for s in steps]
    assert steps[0].kind == "manual" and "terraform apply" in steps[0].note
    # Ningún paso aplica Terraform por su cuenta (regla 7: un apply cada vez, revisado).
    assert not any("terraform apply" in s.run for s in steps)
    # Los workers comparten cola: cada uno se para (wait) antes de arrancar el siguiente.
    order = [k for k in kinds if k in ("background", "wait")]
    assert order == ["background", "wait", "background", "wait"]
    # El ledger del indexer vive en PostgreSQL: las migraciones, antes que cualquier paso que
    # lo use (14 A.10, medido el 13-12-2026: el índice de AI Search falló sin las tablas).
    assert steps[1].name == "migraciones-postgresql"


def test_invalid_runbooks_are_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("steps:\n  - {name: w, kind: background, run: worker}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="wait"):
        rehydrate.load_runbook(bad)
    bad.write_text("steps:\n  - {name: x, kind: wait}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="until"):
        rehydrate.load_runbook(bad)


@pytest.mark.parametrize(("text", "seconds"), [("9s", 9), ("5m12s", 312), ("1h2m3s", 3723)])
def test_parse_duration(text: str, seconds: int) -> None:
    assert rehydrate.parse_duration(text) == seconds


def test_parse_apply_log_reads_creation_times_only() -> None:
    log = """
azurerm_search_service.main[0]: Creating...
azurerm_search_service.main[0]: Still creating... [10s elapsed]
azurerm_search_service.main[0]: Creation complete after 1m40s [id=/subscriptions/x/srch]
azurerm_eventhub.log["knowledge.documents"]: Creation complete after 9s [id=/x]
azurerm_postgresql_flexible_server.vector_db[0]: Creation complete after 6m2s [id=/x]
azurerm_resource_group.main: Modifications complete after 2s [id=/x]
"""
    assert rehydrate.parse_apply_log(log) == {
        "azurerm_search_service.main[0]": 100,
        'azurerm_eventhub.log["knowledge.documents"]': 9,
        "azurerm_postgresql_flexible_server.vector_db[0]": 362,
    }


def test_read_env_file(tmp_path: Path) -> None:
    env = tmp_path / "env.sh"
    env.write_text(
        "# comentario\nexport A=1\nB='con espacios'\nexport C=\"x\" # nota\nno es variable\n",
        encoding="utf-8",
    )
    assert rehydrate.read_env_file(env) == {"A": "1", "B": "con espacios", "C": "x"}


def _steps(*raw: dict[str, Any]) -> list[Any]:
    return [rehydrate.Step(**r) for r in raw]


def test_execute_times_each_step_and_stops_background_workers_after_the_wait() -> None:
    clock = FakeClock()
    processes: list[FakeProcess] = []
    checks = iter([1, 1, 0])  # la espera se cumple a la tercera
    commands: list[str] = []

    def run(command: str, env: Mapping[str, str]) -> int:
        commands.append(command)
        clock.now += 2
        return next(checks) if command == "check" else 0

    def start(command: str, env: Mapping[str, str]) -> FakeProcess:
        process = FakeProcess()
        processes.append(process)
        return process

    steps = _steps(
        {"name": "infra", "kind": "manual", "note": "apply"},
        {"name": "worker", "kind": "background", "run": "worker"},
        {"name": "carga", "kind": "run", "run": "producer"},
        {"name": "espera", "kind": "wait", "until": "check", "every_s": 10},
    )
    confirmed: list[str] = []
    report = rehydrate.execute(
        steps,
        env={},
        runbook="r.yaml",
        run=run,
        start=start,
        stop=lambda process: process.terminate(),
        confirm=lambda step: confirmed.append(step.name),
        clock=clock,
        sleep=clock.sleep,
    )
    assert confirmed == ["infra"]
    assert [s.name for s in report.steps] == ["infra", "worker", "carga", "espera"]
    assert all(s.ok for s in report.steps)
    wait = report.steps[-1]
    assert wait.seconds == 3 * 2 + 2 * 10 and wait.detail == "3 comprobaciones"
    assert processes[0].terminated
    assert "| **Total** | | **28** | |" in report.markdown()


def test_a_failed_step_stops_the_runbook_and_a_wait_can_time_out() -> None:
    clock = FakeClock()
    steps = _steps(
        {"name": "worker", "kind": "background", "run": "worker"},
        {"name": "espera", "kind": "wait", "until": "check", "every_s": 60, "timeout_s": 120},
        {"name": "despues", "kind": "run", "run": "nunca"},
    )
    process = FakeProcess()
    report = rehydrate.execute(
        steps,
        env={},
        runbook="r.yaml",
        run=lambda command, env: 1,
        start=lambda command, env: process,
        stop=lambda process: process.terminate(),
        clock=clock,
        sleep=clock.sleep,
    )
    assert [s.name for s in report.steps] == ["worker", "espera"]
    assert not report.steps[-1].ok and "120 s" in report.steps[-1].detail
    assert process.terminated


def test_plan_mode_only_lists_steps(capsys: pytest.CaptureFixture[str]) -> None:
    assert rehydrate.main([str(RUNBOOK)]) == 0
    out = capsys.readouterr().out
    assert "[manual] infraestructura" in out and "[wait] espera-ai-search" in out


class _RunningProcess:
    pid = 4242

    def __init__(self) -> None:
        self.waited = False

    def poll(self) -> int | None:
        return None

    def wait(self, timeout: float | None = None) -> int:
        self.waited = True
        return 0


def test_stop_kills_the_whole_worker_tree_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    # bash → uv → python: terminate() solo mataba bash (14 A.10, medido el 13-12-2026).
    calls: list[list[str]] = []
    monkeypatch.setattr(rehydrate.sys, "platform", "win32")
    monkeypatch.setattr(rehydrate.subprocess, "run", lambda args, **kw: calls.append(args))
    process = _RunningProcess()
    rehydrate._stop(process)
    assert calls == [["taskkill", "/T", "/F", "/PID", "4242"]] and process.waited


def test_stop_kills_the_process_group_on_posix(monkeypatch: pytest.MonkeyPatch) -> None:
    killed: list[tuple[int, int]] = []
    monkeypatch.setattr(rehydrate.sys, "platform", "linux")
    monkeypatch.setattr(
        rehydrate.os, "killpg", lambda pid, sig: killed.append((pid, sig)), raising=False
    )
    rehydrate._stop(_RunningProcess())
    assert killed == [(4242, rehydrate.signal.SIGTERM)]


def test_the_pgvector_wait_checks_rows_not_only_the_queue() -> None:
    steps = {s.name: s for s in rehydrate.load_runbook(RUNBOOK)}
    assert "pgvector-count --min 131" in steps["espera-pgvector"].until


def test_the_smoke_test_does_not_overwrite_the_reference_reports() -> None:
    steps = {s.name: s for s in rehydrate.load_runbook(RUNBOOK)}
    evals = [c for c in steps["humo-retrieval"].run.split("&&") if "retrieval_eval" in c]
    assert evals and all("--out .tmp/" in c for c in evals)


def test_the_database_is_destroyed_before_its_entra_admin() -> None:
    # El admin de Entra ID es dueño de las tablas: borrarlo antes que la base de datos falla con
    # `AadAuthPrincipalDropFailed` (cierre de la 14 A, 13-12-2026).
    vector_db = (REPO / "infra" / "terraform" / "azure" / "vector_db.tf").read_text(
        encoding="utf-8"
    )
    database = vector_db.split('resource "azurerm_postgresql_flexible_server_database"')[1]
    database = database.split("\nresource ")[0]
    assert (
        "depends_on = [azurerm_postgresql_flexible_server_active_directory_administrator.me]"
        in (database)
    )
