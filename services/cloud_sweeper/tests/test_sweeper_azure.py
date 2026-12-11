"""Adaptador de ARM y ejecución desde el entorno con un transporte HTTP falso (sin red)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from azure.core.credentials import AccessToken

from cloud_sweeper.azure import ARM, ArmBudget, ArmInventory, latest_stable, mask
from cloud_sweeper.config import SweeperConfig
from cloud_sweeper.policy import CloudResource
from cloud_sweeper.ports import DeleteRefusedError
from cloud_sweeper.runner import run_from_env

SUB = "00000000-0000-0000-0000-000000000001"
GROUP = f"/subscriptions/{SUB}/resourceGroups/rg-genaipocs-dev"
SEARCH_ID = f"{GROUP}/providers/Microsoft.Search/searchServices/srch-x"


class FakeCredential:
    def get_token(self, *scopes: str, **kwargs: Any) -> AccessToken:
        assert scopes == (f"{ARM}/.default",)
        return AccessToken("token", 0)


class FakeArm:
    """Simula Resource Manager: dos páginas de recursos, el proveedor y el presupuesto."""

    def __init__(self, *, delete_status: int = 202, budget: dict[str, Any] | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self.delete_status = delete_status
        self.budget = budget

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.headers["Authorization"] == "Bearer token"
        path = request.url.path
        if path.endswith("/resources") and "page" not in request.url.params:
            return httpx.Response(
                200,
                json={
                    "value": [
                        {
                            "id": SEARCH_ID,
                            "name": "srch-x",
                            "type": "Microsoft.Search/searchServices",
                            "tags": {"layer": "ephemeral", "expires_on": "2026-12-10"},
                        }
                    ],
                    "nextLink": f"{ARM}{GROUP}/resources?api-version=2021-04-01&page=2",
                },
            )
        if path.endswith("/resources"):
            item = {"id": f"{GROUP}/x/ag", "name": "ag", "type": "microsoft.insights/actiongroups"}
            return httpx.Response(200, json={"value": [{**item, "tags": None}]})
        if path.endswith("/providers/Microsoft.Search"):
            versions = ["2025-10-01-preview", "2025-05-01", "2024-06-01-preview", "2023-11-01"]
            return httpx.Response(
                200,
                json={
                    "resourceTypes": [
                        {"resourceType": "operations", "apiVersions": ["2015-08-19"]},
                        {"resourceType": "searchServices", "apiVersions": versions},
                    ]
                },
            )
        if request.method == "DELETE":
            if self.delete_status == 409:
                error = {"code": "Conflict", "message": f"en uso por /subscriptions/{SUB}/x"}
                return httpx.Response(409, json={"error": error})
            return httpx.Response(self.delete_status)
        if "/budgets/" in path:
            if self.budget is None:
                return httpx.Response(404, json={"error": {"code": "NotFound"}})
            return httpx.Response(200, json={"properties": self.budget})
        raise AssertionError(f"petición inesperada: {request.method} {request.url}")


def client(arm: FakeArm) -> httpx.Client:
    return httpx.Client(base_url=ARM, transport=httpx.MockTransport(arm))


def inventory(arm: FakeArm) -> ArmInventory:
    return ArmInventory(
        subscription_id=SUB,
        resource_group="rg-genaipocs-dev",
        credential=FakeCredential(),
        client=client(arm),
    )


def test_lists_every_page_with_tags() -> None:
    resources = inventory(FakeArm()).list_resources()
    assert [(r.name, dict(r.tags)) for r in resources] == [
        ("srch-x", {"layer": "ephemeral", "expires_on": "2026-12-10"}),
        ("ag", {}),
    ]


def test_delete_uses_the_latest_stable_api_version_of_the_type_once() -> None:
    arm = FakeArm()
    inv = inventory(arm)
    search = CloudResource(id=SEARCH_ID, name="srch-x", type="Microsoft.Search/searchServices")
    inv.delete(search)
    inv.delete(search)
    deletes = [r for r in arm.requests if r.method == "DELETE"]
    assert [r.url.params["api-version"] for r in deletes] == ["2025-05-01", "2025-05-01"]
    assert sum(r.url.path.endswith("Microsoft.Search") for r in arm.requests) == 1


@pytest.mark.parametrize("status", [200, 202, 204, 404])
def test_accepted_or_already_gone_is_not_an_error(status: int) -> None:
    search = CloudResource(id=SEARCH_ID, name="srch-x", type="Microsoft.Search/searchServices")
    inventory(FakeArm(delete_status=status)).delete(search)


def test_a_conflict_is_a_retryable_refusal_without_ids() -> None:
    search = CloudResource(id=SEARCH_ID, name="srch-x", type="Microsoft.Search/searchServices")
    with pytest.raises(DeleteRefusedError) as error:
        inventory(FakeArm(delete_status=409)).delete(search)
    assert "Conflict" in str(error.value) and SUB not in str(error.value)


def test_unknown_types_are_refused() -> None:
    other = CloudResource(id=SEARCH_ID, name="x", type="Microsoft.Search/nope")
    with pytest.raises(DeleteRefusedError, match="api-version"):
        inventory(FakeArm()).delete(other)


def test_latest_stable_and_mask() -> None:
    assert latest_stable(["2024-01-01-preview", "2023-05-01", "2022-01-01"]) == "2023-05-01"
    assert latest_stable(["2024-01-01-preview", "2023-01-01-preview"]) == "2024-01-01-preview"
    assert mask(f"sub {SUB}") == "sub <id>"


@pytest.mark.parametrize(
    ("budget", "ratio"),
    [
        ({"amount": 10, "currentSpend": {"amount": 4.5, "unit": "EUR"}}, 0.45),
        ({"amount": 10}, 0.0),
        ({"amount": 0, "currentSpend": {"amount": 1}}, None),
        (None, None),
    ],
)
def test_budget_ratio(budget: dict[str, Any] | None, ratio: float | None) -> None:
    reader = ArmBudget(
        subscription_id=SUB,
        resource_group="rg-genaipocs-dev",
        budget_name="budget-genaipocs-dev",
        credential=FakeCredential(),
        client=client(FakeArm(budget=budget)),
    )
    assert reader.spend_ratio() == ratio


ENV = {
    "SWEEPER__SUBSCRIPTION_ID": SUB,
    "SWEEPER__RESOURCE_GROUP": "rg-genaipocs-dev",
    "SWEEPER__BUDGET_NAME": "budget-genaipocs-dev",
    "SWEEPER__CLIENT_ID": "client",
}


def test_config_defaults_to_a_dry_run() -> None:
    config = SweeperConfig.from_env(ENV)
    assert (config.apply, config.kill_ratio, config.client_id) == (False, 0.9, "client")
    with pytest.raises(KeyError, match="SWEEPER__BUDGET_NAME"):
        SweeperConfig.from_env({k: v for k, v in ENV.items() if "BUDGET" not in k})
    with pytest.raises(ValueError, match="KILL_RATIO"):
        SweeperConfig.from_env({**ENV, "SWEEPER__KILL_RATIO": "0"})


@pytest.mark.parametrize(("apply", "deletes"), [("false", 0), ("true", 1)])
def test_run_from_env(apply: str, deletes: int) -> None:
    arm = FakeArm(budget={"amount": 10, "currentSpend": {"amount": 1}})
    report = run_from_env(
        {**ENV, "SWEEPER__APPLY": apply},
        credential_factory=lambda config: FakeCredential(),
        client=client(arm),
        now=datetime(2026, 12, 11, tzinfo=UTC),
    )
    assert report.summary()["to_delete"] == ["srch-x"]
    assert sum(r.method == "DELETE" for r in arm.requests) == deletes
