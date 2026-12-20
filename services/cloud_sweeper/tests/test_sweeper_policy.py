"""Regla del barrido y caso de uso con un inventario en memoria (sin nube)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from cloud_sweeper.policy import (
    CloudResource,
    Reason,
    budget_exceeded,
    classify,
    parse_expiry,
)
from cloud_sweeper.ports import DeleteRefusedError
from cloud_sweeper.sweep import sweep

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


def res(name: str, **tags: str) -> CloudResource:
    return CloudResource(id=f"/rg/{name}", name=name, type="Microsoft.Test/things", tags=tags)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-12-11", datetime(2026, 12, 11, tzinfo=UTC)),
        ("2026-12-11T18:30:00Z", datetime(2026, 12, 11, 18, 30, tzinfo=UTC)),
        ("2026-12-11T19:30:00+01:00", datetime(2026, 12, 11, 18, 30, tzinfo=UTC)),
        ("2026-12-11T18:30:00", None),  # sin zona: no se adivina
        # Formato de etiqueta de GCP (sin ":" ni mayúsculas), siempre UTC (checkpoint S→13).
        ("2026-12-11t18-30z", datetime(2026, 12, 11, 18, 30, tzinfo=UTC)),
        ("2026-12-11T18-30Z", datetime(2026, 12, 11, 18, 30, tzinfo=UTC)),
        ("2026-12-11t25-00z", None),
        ("2026-12-11t18-30", None),
        ("mañana", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_expiry(value: str | None, expected: datetime | None) -> None:
    assert parse_expiry(value) == expected


@pytest.mark.parametrize(
    ("tags", "delete", "reason"),
    [
        ({"layer": "base"}, False, Reason.BASE),
        ({"layer": "base", "expires_on": "2020-01-01"}, False, Reason.BASE),
        ({}, False, Reason.UNTAGGED),
        ({"project": "genaipocs"}, False, Reason.UNTAGGED),
        ({"layer": "otra"}, False, Reason.UNKNOWN_LAYER),
        ({"layer": "ephemeral", "expires_on": "2026-12-12"}, False, Reason.NOT_EXPIRED),
        ({"layer": "ephemeral", "expires_on": "2026-12-11"}, True, Reason.EXPIRED),
        ({"layer": "ephemeral", "expires_on": "2026-12-11T12:00:00Z"}, True, Reason.EXPIRED),
        ({"layer": "ephemeral"}, True, Reason.NO_EXPIRY),
        ({"layer": "ephemeral", "expires_on": "pronto"}, True, Reason.NO_EXPIRY),
        ({"Layer": "ephemeral", "Expires_On": "2026-12-01"}, True, Reason.EXPIRED),
    ],
)
def test_classify_by_tags(tags: dict[str, str], delete: bool, reason: Reason) -> None:
    decision = classify(res("r", **tags), now=NOW, budget_exceeded=False)
    assert (decision.delete, decision.reason) == (delete, reason)


def test_over_budget_the_whole_ephemeral_layer_goes_but_never_the_base() -> None:
    future = {"layer": "ephemeral", "expires_on": "2027-01-01"}
    assert classify(res("e", **future), now=NOW, budget_exceeded=True).reason == Reason.BUDGET
    assert not classify(res("b", layer="base"), now=NOW, budget_exceeded=True).delete
    assert not classify(res("u"), now=NOW, budget_exceeded=True).delete


@pytest.mark.parametrize(
    ("ratio", "exceeded"), [(None, False), (0.0, False), (0.89, False), (0.9, True), (1.3, True)]
)
def test_budget_exceeded(ratio: float | None, exceeded: bool) -> None:
    assert budget_exceeded(ratio, kill_ratio=0.9) is exceeded


class FakeInventory:
    def __init__(self, resources: list[CloudResource], refuse: dict[str, int]) -> None:
        self.resources = resources
        self.refuse = dict(refuse)  # nombre → veces que se rechaza antes de aceptar
        self.deleted: list[str] = []

    def list_resources(self) -> list[CloudResource]:
        return [r for r in self.resources if r.name not in self.deleted]

    def delete(self, resource: CloudResource) -> None:
        if self.refuse.get(resource.name, 0) > 0:
            self.refuse[resource.name] -= 1
            raise DeleteRefusedError("Conflict: en uso")
        self.deleted.append(resource.name)


class FakeBudget:
    def __init__(self, ratio: float | None) -> None:
        self.ratio = ratio

    def spend_ratio(self) -> float | None:
        return self.ratio


RESOURCES = [
    res("rg-base", layer="base"),
    res("srch", layer="ephemeral", expires_on="2026-12-10"),
    res("psql", layer="ephemeral", expires_on="2027-01-01"),
    res("smart-detector"),
]


def test_dry_run_decides_but_deletes_nothing() -> None:
    inventory = FakeInventory(RESOURCES, {})
    report = sweep(inventory, FakeBudget(0.1), now=NOW, kill_ratio=0.9, apply=False)
    assert [d.resource.name for d in report.to_delete] == ["srch"]
    assert inventory.deleted == []
    summary = report.summary()
    assert summary["reasons"] == {"base": 1, "caducado": 1, "vigente": 1, "sin_etiqueta": 1}
    assert summary["to_delete"] == ["srch"]


def test_apply_deletes_the_expired_only() -> None:
    inventory = FakeInventory(RESOURCES, {})
    report = sweep(inventory, FakeBudget(0.1), now=NOW, kill_ratio=0.9, apply=True)
    assert inventory.deleted == ["srch"]
    assert report.deleted == ["srch"] and report.refused == {}


def test_over_budget_apply_deletes_every_ephemeral() -> None:
    inventory = FakeInventory(RESOURCES, {})
    report = sweep(inventory, FakeBudget(0.95), now=NOW, kill_ratio=0.9, apply=True)
    assert sorted(inventory.deleted) == ["psql", "srch"]
    assert report.budget_exceeded


def test_refused_deletions_are_retried_in_later_passes() -> None:
    waits: list[int] = []
    inventory = FakeInventory(RESOURCES, {"srch": 1})
    report = sweep(
        inventory,
        FakeBudget(None),
        now=NOW,
        kill_ratio=0.9,
        apply=True,
        wait=lambda: waits.append(1),
    )
    assert inventory.deleted == ["srch"] and report.refused == {} and waits == [1]


def test_what_is_still_refused_after_the_last_pass_is_reported() -> None:
    inventory = FakeInventory(RESOURCES, {"srch": 5})
    report = sweep(inventory, FakeBudget(None), now=NOW, kill_ratio=0.9, apply=True, passes=2)
    assert inventory.deleted == [] and report.refused == {"srch": "Conflict: en uso"}
