"""Adaptador de GCP (fase 15.2) con un transporte HTTP falso: sin red, sin gcloud y sin coste."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime

import httpx
import pytest

from cloud_sweeper.config import SweeperConfig
from cloud_sweeper.gcp import (
    ASSET_API,
    METADATA_TOKEN_URL,
    AssetInventory,
    BudgetNotification,
    GcloudToken,
    MetadataToken,
    NoBudgetData,
    NotificationBudget,
    budget_from_push,
    build_ports,
    delete_url,
    mask,
)
from cloud_sweeper.policy import CloudResource
from cloud_sweeper.ports import DeleteRefusedError
from cloud_sweeper.runner import run_from_env

PROJECT = "genaipocs-dev-test"
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
RUN_OLD = f"//run.googleapis.com/projects/{PROJECT}/locations/europe-west4/services/retrieval"
RUN_NEW = f"//run.googleapis.com/projects/{PROJECT}/locations/europe-west4/services/edge-api"
TOPIC = f"//pubsub.googleapis.com/projects/{PROJECT}/topics/billing.budget-alerts"
GCP_ENV = {
    "SWEEPER__CLOUD": "gcp",
    "SWEEPER__GCP_PROJECT": PROJECT,
    "SWEEPER__APPLY": "true",
}


PROJECT_TYPE = "cloudresourcemanager.googleapis.com/Project"


def resource(full_name: str, asset_type: str = "x") -> CloudResource:
    return CloudResource(full_name, full_name.rsplit("/", 1)[-1], asset_type)


class FakeGcp:
    """Simula Cloud Asset Inventory (dos páginas) y los borrados por la API de cada servicio."""

    def __init__(self, delete_status: int = 200) -> None:
        self.delete_status = delete_status
        self.requests: list[httpx.Request] = []
        self.deleted: list[str] = []
        self.pages = [
            {
                "results": [
                    {
                        "name": TOPIC,
                        "assetType": "pubsub.googleapis.com/Topic",
                        "displayName": "billing.budget-alerts",
                        "labels": {"layer": "base", "project": "genaipocs"},
                    },
                    {
                        "name": RUN_OLD,
                        "assetType": "run.googleapis.com/Service",
                        "labels": {"layer": "ephemeral", "expires_on": "2026-12-20t09-00z"},
                    },
                ],
                "nextPageToken": "p2",
            },
            {
                "results": [
                    {
                        "name": RUN_NEW,
                        "assetType": "run.googleapis.com/Service",
                        "displayName": "edge-api",
                        "labels": {"layer": "ephemeral", "expires_on": "2026-12-20t18-00z"},
                    }
                ]
            },
        ]

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.headers["Authorization"] == "Bearer token"
        url = str(request.url)
        if request.method == "GET" and url.startswith(f"{ASSET_API}/projects/{PROJECT}:"):
            assert request.url.params["query"] == "labels.layer:*"
            page = 1 if request.url.params.get("pageToken") == "p2" else 0
            return httpx.Response(200, json=self.pages[page])
        if request.method == "DELETE":
            if self.delete_status >= 400:
                error = {"status": "FAILED_PRECONDITION", "message": "in use by 123456789012"}
                return httpx.Response(self.delete_status, json={"error": error})
            self.deleted.append(url)
            return httpx.Response(self.delete_status, json={"name": "operations/1"})
        return httpx.Response(500)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))


def inventory(fake: FakeGcp) -> AssetInventory:
    return AssetInventory(project=PROJECT, token=lambda: "token", client=fake.client())


def test_lists_labelled_resources_across_pages() -> None:
    resources = inventory(FakeGcp()).list_resources()
    assert [(r.name, r.type) for r in resources] == [
        ("billing.budget-alerts", "pubsub.googleapis.com/Topic"),
        ("retrieval", "run.googleapis.com/Service"),  # sin displayName: último tramo del nombre
        ("edge-api", "run.googleapis.com/Service"),
    ]
    assert resources[1].tags["expires_on"] == "2026-12-20t09-00z"


@pytest.mark.parametrize(
    ("full_name", "url"),
    [
        (RUN_OLD, f"https://run.googleapis.com/v2/projects/{PROJECT}/locations/europe-west4/services/retrieval"),
        (TOPIC, f"https://pubsub.googleapis.com/v1/projects/{PROJECT}/topics/billing.budget-alerts"),
        ("//storage.googleapis.com/genaipocs-dev-docs", "https://storage.googleapis.com/storage/v1/b/genaipocs-dev-docs"),
        (f"//cloudsql.googleapis.com/projects/{PROJECT}/instances/pg", f"https://sqladmin.googleapis.com/v1/projects/{PROJECT}/instances/pg"),
        (f"//compute.googleapis.com/projects/{PROJECT}/zones/europe-west4-a/instances/vm", f"https://compute.googleapis.com/compute/v1/projects/{PROJECT}/zones/europe-west4-a/instances/vm"),
        (f"//aiplatform.googleapis.com/projects/{PROJECT}/locations/europe-west4/ragCorpora/7", f"https://europe-west4-aiplatform.googleapis.com/v1/projects/{PROJECT}/locations/europe-west4/ragCorpora/7"),
        (f"//discoveryengine.googleapis.com/projects/{PROJECT}/locations/global/collections/c", f"https://discoveryengine.googleapis.com/v1/projects/{PROJECT}/locations/global/collections/c"),
        (f"//discoveryengine.googleapis.com/projects/{PROJECT}/locations/eu/collections/c", f"https://eu-discoveryengine.googleapis.com/v1/projects/{PROJECT}/locations/eu/collections/c"),
    ],
)  # fmt: skip
def test_full_resource_name_maps_to_the_service_rest_url(full_name: str, url: str) -> None:
    assert delete_url(resource(full_name)) == url


@pytest.mark.parametrize(
    ("full_name", "asset_type", "message"),
    [
        ("//apigee.googleapis.com/organizations/o", "apigee.x/Organization", "sin borrado"),
        ("//cloudresourcemanager.googleapis.com/projects/p", PROJECT_TYPE, "protegido"),
        ("projects/x/topics/y", "pubsub.googleapis.com/Topic", "no reconocido"),
        ("//aiplatform.googleapis.com/projects/p/ragCorpora/7", "x/RagCorpus", "sin ubicación"),
    ],
)  # fmt: skip
def test_unknown_or_protected_types_are_refused(
    full_name: str, asset_type: str, message: str
) -> None:
    # Conservador: lo que no sabe borrar lo informa como rechazado, nunca lo intenta a ciegas.
    with pytest.raises(DeleteRefusedError, match=message):
        delete_url(resource(full_name, asset_type))


@pytest.mark.parametrize("status", [200, 204, 404])
def test_delete_accepts_operation_no_content_and_gone(status: int) -> None:
    fake = FakeGcp(delete_status=status)
    inventory(fake).delete(resource(RUN_OLD))
    assert fake.requests[-1].method == "DELETE"


def test_delete_refusal_is_retryable_and_masks_numbers() -> None:
    with pytest.raises(DeleteRefusedError) as error:
        inventory(FakeGcp(delete_status=400)).delete(resource(RUN_OLD))
    assert str(error.value) == "HTTP 400: FAILED_PRECONDITION in use by <n>"
    assert mask("cuenta 0123456789 y 42") == "cuenta <n> y 42"


def push(data: dict[str, object]) -> dict[str, object]:
    encoded = base64.b64encode(json.dumps(data).encode()).decode()
    return {"message": {"data": encoded, "attributes": {"schemaVersion": "1.0"}}}


NOTIFICATION = {
    "budgetDisplayName": "genaipocs-dev-phase",
    "alertThresholdExceeded": 0.9,
    "costAmount": 9.9,
    "costIntervalStart": "2026-12-19T00:00:00Z",
    "budgetAmount": 11.0,
    "budgetAmountType": "SPECIFIED_AMOUNT",
    "currencyCode": "EUR",
}


def test_budget_notification_from_a_push_message() -> None:
    notification = BudgetNotification.from_push(push(NOTIFICATION))
    assert notification == BudgetNotification("genaipocs-dev-phase", 9.9, 11.0, "EUR")
    assert NotificationBudget(notification, "genaipocs-dev-phase").spend_ratio() == 0.9


def test_other_budgets_and_zero_amount_give_no_ratio() -> None:
    # El aviso mensual (1 €) va al mismo topic: el umbral del barrido es del de la fase.
    monthly = BudgetNotification("genaipocs-dev-monthly", 0.95, 1.0)
    assert NotificationBudget(monthly, "genaipocs-dev-phase").spend_ratio() is None
    empty = BudgetNotification("genaipocs-dev-phase", 1.0, 0.0)
    assert NotificationBudget(empty, "genaipocs-dev-phase").spend_ratio() is None
    assert NoBudgetData().spend_ratio() is None


def test_metadata_token_is_cached_until_close_to_expiry() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert str(request.url) == METADATA_TOKEN_URL
        assert request.headers["Metadata-Flavor"] == "Google"
        return httpx.Response(200, json={"access_token": f"t{len(calls)}", "expires_in": 3599})

    now = [0.0]
    token = MetadataToken(httpx.Client(transport=httpx.MockTransport(handler)), lambda: now[0])
    assert (token(), token()) == ("t1", "t1")
    now[0] = 3599 - 299
    assert token() == "t2"


def test_gcloud_token_impersonates_when_asked() -> None:
    commands: list[list[str]] = []

    def run(command: list[str]) -> str:
        commands.append(command)
        return "local-token\n"

    assert GcloudToken("sa@x.iam.gserviceaccount.com", run=run)() == "local-token"
    assert commands[0][1:] == [
        "auth",
        "print-access-token",
        "--impersonate-service-account=sa@x.iam.gserviceaccount.com",
    ]


def test_build_ports_follows_the_multicloud_contract() -> None:
    config = SweeperConfig.from_env(
        {**GCP_ENV, "SWEEPER__GCP_ASSET_QUERY": "labels.layer:ephemeral"}
    )
    ports = build_ports(config, token=lambda: "token")
    assert isinstance(ports.inventory, AssetInventory)
    assert isinstance(ports.budget, NoBudgetData)
    assert ports.flags is None
    with pytest.raises(KeyError, match="SWEEPER__GCP_PROJECT"):
        build_ports(SweeperConfig.from_env({"SWEEPER__CLOUD": "gcp"}), token=lambda: "token")


def test_scheduled_run_deletes_only_what_expired(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeGcp()
    _patch_ports(monkeypatch, fake)
    report = run_from_env(GCP_ENV, now=NOW)
    assert report.summary()["reasons"] == {"base": 1, "caducado": 1, "vigente": 1}
    assert fake.deleted == [delete_url(resource(RUN_OLD))]


def test_budget_push_over_the_threshold_deletes_all_the_ephemeral_layer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeGcp()
    _patch_ports(monkeypatch, fake)
    config = SweeperConfig.from_env(GCP_ENV)
    report = run_from_env(GCP_ENV, now=NOW, budget=budget_from_push(config, push(NOTIFICATION)))
    assert report.budget_exceeded
    assert sorted(fake.deleted) == sorted(delete_url(resource(n)) for n in (RUN_OLD, RUN_NEW))
    assert TOPIC.removeprefix("//pubsub.googleapis.com/") not in " ".join(fake.deleted)


def test_dry_run_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeGcp()
    _patch_ports(monkeypatch, fake)
    env = {k: v for k, v in GCP_ENV.items() if k != "SWEEPER__APPLY"}
    report = run_from_env(env, now=NOW)
    assert report.summary()["to_delete"] == ["retrieval"]
    assert fake.deleted == []


def _patch_ports(monkeypatch: pytest.MonkeyPatch, fake: FakeGcp) -> None:
    # El runner llama a `build_ports(config)`: se le inyectan el token y el transporte falsos.
    from cloud_sweeper import gcp

    original = gcp.build_ports
    monkeypatch.setattr(
        gcp,
        "build_ports",
        lambda config: original(config, token=lambda: "token", client=fake.client()),
    )
