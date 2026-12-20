"""Núcleo multinube del barrido (checkpoint S→13): selector de nube y adaptador por módulo."""

from __future__ import annotations

import sys
import types
from datetime import UTC, datetime

import pytest

from cloud_sweeper.config import SweeperConfig
from cloud_sweeper.policy import CloudResource
from cloud_sweeper.ports import SweepPorts
from cloud_sweeper.runner import cloud_ports, run_from_env

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
GCP_ENV = {
    "SWEEPER__CLOUD": "gcp",
    "SWEEPER__GCP_PROJECT": "genaipocs-dev-test",
    "SWEEPER__APPLY": "true",
}


class Inventory:
    def __init__(self) -> None:
        self.deleted: list[str] = []
        self.resources = [
            CloudResource("1", "bucket-base", "storage", {"layer": "base"}),
            CloudResource(
                "2", "run-old", "run", {"layer": "ephemeral", "expires_on": "2026-12-20t09-00z"}
            ),
            CloudResource(
                "3", "run-new", "run", {"layer": "ephemeral", "expires_on": "2026-12-20t18-00z"}
            ),
        ]

    def list_resources(self) -> list[CloudResource]:
        return [r for r in self.resources if r.name not in self.deleted]

    def delete(self, resource: CloudResource) -> None:
        self.deleted.append(resource.name)


class Budget:
    def __init__(self, ratio: float | None) -> None:
        self.ratio = ratio

    def spend_ratio(self) -> float | None:
        return self.ratio


@pytest.fixture
def fake_gcp(monkeypatch: pytest.MonkeyPatch) -> Inventory:
    """Sustituye `cloud_sweeper.gcp` por un módulo con `build_ports` en memoria."""
    inventory = Inventory()
    module = types.ModuleType("cloud_sweeper.gcp")

    def build_ports(config: SweeperConfig) -> SweepPorts:
        assert config.setting("GCP_PROJECT") == "genaipocs-dev-test"
        return SweepPorts(inventory, Budget(0.1))

    module.build_ports = build_ports  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "cloud_sweeper.gcp", module)
    return inventory


def test_azure_is_the_default_and_keeps_its_required_keys() -> None:
    with pytest.raises(KeyError, match="SWEEPER__SUBSCRIPTION_ID"):
        SweeperConfig.from_env({})


def test_other_clouds_do_not_need_the_azure_keys() -> None:
    config = SweeperConfig.from_env(GCP_ENV)
    assert (config.cloud, config.subscription_id, config.budget_name) == ("gcp", "", "")
    assert config.setting("GCP_PROJECT") == "genaipocs-dev-test"
    assert config.setting("GCP_BUDGET_TOPIC", "budget") == "budget"
    with pytest.raises(KeyError, match="SWEEPER__GCP_BUDGET_TOPIC"):
        config.setting("GCP_BUDGET_TOPIC")


@pytest.mark.parametrize("cloud", ["AWS", " gcp "])
def test_cloud_is_normalised(cloud: str) -> None:
    assert SweeperConfig.from_env({"SWEEPER__CLOUD": cloud}).cloud == cloud.strip().lower()


def test_unknown_cloud_is_rejected() -> None:
    with pytest.raises(ValueError, match="CLOUD desconocida"):
        SweeperConfig.from_env({"SWEEPER__CLOUD": "oci"})


def test_a_cloud_without_module_fails_loudly(monkeypatch: pytest.MonkeyPatch) -> None:
    # Una red de seguridad mal configurada no debe pasar por un simulacro vacío.
    monkeypatch.setitem(sys.modules, "cloud_sweeper.aws", None)
    with pytest.raises(NotImplementedError, match="aws"):
        cloud_ports(SweeperConfig.from_env({"SWEEPER__CLOUD": "aws"}))


def test_run_from_env_uses_the_cloud_module(fake_gcp: Inventory) -> None:
    report = run_from_env(GCP_ENV, now=NOW)
    assert report.summary()["to_delete"] == ["run-old"]
    assert fake_gcp.deleted == ["run-old"]


def test_an_event_trigger_can_pass_the_budget(fake_gcp: Inventory) -> None:
    # El aviso del presupuesto (Pub/Sub en GCP, SNS en AWS) trae el gasto: toda la capa efímera.
    report = run_from_env(GCP_ENV, now=NOW, budget=Budget(0.95))
    assert report.budget_exceeded
    assert sorted(fake_gcp.deleted) == ["run-new", "run-old"]
