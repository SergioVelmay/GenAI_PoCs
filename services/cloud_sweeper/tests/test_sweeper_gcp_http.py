"""Servicio HTTP del barrido en Cloud Run (fase 15.2): rutas, avisos de presupuesto y errores."""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx
import pytest

from cloud_sweeper.gcp_http import handle
from cloud_sweeper.ports import BudgetReader
from cloud_sweeper.sweep import SweepReport

ENV = {"SWEEPER__CLOUD": "gcp", "SWEEPER__GCP_PROJECT": "genaipocs-dev-test"}


class FakeRun:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.budgets: list[BudgetReader | None] = []

    def __call__(self, env: Any, *, budget: BudgetReader | None = None) -> SweepReport:
        if self.error:
            raise self.error
        self.budgets.append(budget)
        ratio = budget.spend_ratio() if budget else None
        return SweepReport(apply=False, budget_exceeded=False, spend_ratio=ratio)


def push(name: str, cost: float, amount: float = 11.0) -> bytes:
    data = {"budgetDisplayName": name, "costAmount": cost, "budgetAmount": amount}
    encoded = base64.b64encode(json.dumps(data).encode()).decode()
    return json.dumps({"message": {"data": encoded}}).encode()


def test_scheduled_run_sweeps_without_budget_data() -> None:
    run = FakeRun()
    status, payload = handle("/run", b"", ENV, run=run)
    assert status == 200
    assert payload["spend_ratio"] is None
    assert run.budgets == [None]


def test_phase_budget_notice_passes_the_spend_to_the_sweep() -> None:
    run = FakeRun()
    status, payload = handle("/pubsub", push("genaipocs-dev-phase", 5.5), ENV, run=run)
    assert (status, payload["spend_ratio"]) == (200, 0.5)


def test_custom_phase_budget_name() -> None:
    env = {**ENV, "SWEEPER__GCP_BUDGET_NAME": "otra-fase"}
    status, _ = handle("/pubsub", push("otra-fase", 1.0), env, run=FakeRun())
    assert status == 200


@pytest.mark.parametrize(
    "body",
    [
        push("genaipocs-dev-monthly", 0.99, 1.0),  # el mensual no decide el barrido
        b"no es json",
        json.dumps({"message": {}}).encode(),
        json.dumps({"message": {"data": "e30="}}).encode(),  # {} sin campos
    ],
)
def test_other_or_malformed_notices_are_acknowledged_without_sweeping(body: bytes) -> None:
    run = FakeRun()
    assert handle("/pubsub", body, ENV, run=run) == (204, {})
    assert run.budgets == []


def test_gcp_api_failure_is_a_5xx_so_it_is_retried() -> None:
    run = FakeRun(httpx.ConnectError("sin red"))
    assert handle("/run", b"", ENV, run=run) == (502, {"error": "ConnectError"})


def test_unknown_path() -> None:
    assert handle("/", b"", ENV, run=FakeRun())[0] == 404


class FakeFlaskRequest:
    path = "/pubsub"

    def get_data(self) -> bytes:
        return b"no es json"


def test_function_entry_returns_a_flask_style_tuple(monkeypatch: pytest.MonkeyPatch) -> None:
    from cloud_sweeper.gcp_http import function_entry

    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    assert function_entry(FakeFlaskRequest()) == ("", 204, {"Content-Type": "application/json"})
