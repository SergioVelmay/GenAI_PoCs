"""Consola de operaciones de la 9.P4 sin red: avisos de las tres nubes y sus adaptadores.

GCP y Azure con transporte HTTP simulado (`httpx.MockTransport`); AWS con el `Stubber` de
botocore. El camino real de AWS, contra el emulador, está en `test_case_review_sfn_emulator.py`.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import boto3
import httpx
import pytest
from botocore.exceptions import ClientError
from botocore.stub import Stubber
from pydantic import SecretStr

from orchestrator.cases import deliver_decision, read_notice
from orchestrator.review import ReviewDecision
from orchestrator.review_callbacks import (
    Delivery,
    DurableDecideCallback,
    ReviewNotice,
    StepFunctionsCallback,
    WorkflowsCallback,
    notice_from_payload,
    open_review_callback,
)
from orchestrator.settings import OrchestratorSettings

CALLBACK = (
    "https://workflowexecutions.googleapis.com/v1/projects/genaipocs-dev/locations/europe-west4"
    "/workflows/case-review/executions/abc/callbacks/123_456"
)
DECIDE_URL = "https://func-rev-genaipocs-dev-swc-001.azurewebsites.net/api/reviews/{case_id}"
DECISION = ReviewDecision("ops-ana", True, "Dentro de plazo.")
BODY = {"reviewer": "ops-ana", "approve": True, "note": "Dentro de plazo."}

# Avisos tal como los publica cada nube en case.review_requests.
GCP_NOTICE = {"case_id": "case_eml_1", "specialist": "refunds", "callback_url": CALLBACK}
AWS_NOTICE = {"case_id": "case_eml_1", "specialist": "refunds", "task_token": "AQB-token"}
AZURE_NOTICE = {
    "case_id": "case_eml_1",
    "specialist": "refunds",
    "instance_id": "case_eml_1",
    "event_name": "ReviewDecision",
    "deadline": "2026-12-07T00:00:00+00:00",
}


# ---------- Avisos ----------


@pytest.mark.parametrize(
    ("payload", "cloud", "handle"),
    [
        (GCP_NOTICE, "gcp", CALLBACK),
        (AWS_NOTICE, "aws", "AQB-token"),
        (AZURE_NOTICE, "azure", "case_eml_1"),
    ],
)
def test_the_cloud_is_recognised_by_the_shape_of_the_notice(
    payload: dict[str, Any], cloud: str, handle: str
) -> None:
    assert notice_from_payload(payload) == ReviewNotice(cloud, "case_eml_1", handle)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("payload", "match"),
    [
        ({"task_token": "x"}, "case_id"),
        ({"case_id": "case_eml_1", "specialist": "refunds"}, "callback_url"),
        # Un aviso alterado no puede llevarse el token de Google a otro sitio.
        ({**GCP_NOTICE, "callback_url": "https://evil.example/callbacks/1"}, "https://"),
        ({**GCP_NOTICE, "callback_url": CALLBACK.replace("https", "http")}, "https://"),
    ],
)
def test_invalid_notices_are_rejected(payload: dict[str, Any], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        notice_from_payload(payload)


# ---------- GCP: callback de Workflows ----------


def _http(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def _token() -> str:
    return "ya29.token"


async def test_gcp_posts_the_decision_with_an_access_token() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    async with _http(handler) as http:
        delivery = await WorkflowsCallback(http, _token).deliver(
            notice_from_payload(GCP_NOTICE), DECISION
        )

    assert delivery is Delivery.DELIVERED
    [request] = seen
    assert str(request.url) == CALLBACK and request.method == "POST"
    assert request.headers["Authorization"] == "Bearer ya29.token"
    assert request.headers["Content-Type"] == "application/json"  # Workflows lo exige.
    assert json.loads(request.content) == BODY


@pytest.mark.parametrize("status", [404, 429])
async def test_gcp_finished_or_already_answered_is_not_waiting(status: int) -> None:
    async with _http(lambda _: httpx.Response(status)) as http:
        delivery = await WorkflowsCallback(http, _token).deliver(
            notice_from_payload(GCP_NOTICE), DECISION
        )

    assert delivery is Delivery.NOT_WAITING


async def test_gcp_other_errors_are_raised_and_foreign_hosts_get_no_token() -> None:
    async with _http(lambda _: httpx.Response(403)) as http:
        with pytest.raises(httpx.HTTPStatusError):
            await WorkflowsCallback(http, _token).deliver(notice_from_payload(GCP_NOTICE), DECISION)

    def must_not_call(_: httpx.Request) -> httpx.Response:
        raise AssertionError("No debe salir ninguna petición.")

    forged = ReviewNotice("gcp", "case_eml_1", "https://evil.example/cb")
    async with _http(must_not_call) as http:
        with pytest.raises(ValueError, match="token"):
            await WorkflowsCallback(http, _token).deliver(forged, DECISION)


# ---------- Azure: función decide ----------


async def test_azure_posts_to_decide_with_the_function_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(202, text="Decisión entregada a case_eml_1.")

    async with _http(handler) as http:
        callback = DurableDecideCallback(http, DECIDE_URL, SecretStr("clave-de-funcion"))
        delivery = await callback.deliver(notice_from_payload(AZURE_NOTICE), DECISION)

    assert delivery is Delivery.DELIVERED
    [request] = seen
    assert request.url.path == "/api/reviews/case_eml_1"
    assert request.headers["x-functions-key"] == "clave-de-funcion"
    assert json.loads(request.content) == BODY


@pytest.mark.parametrize(("status", "expected"), [(404, "not_waiting"), (409, "not_waiting")])
async def test_azure_no_wait_or_finished_is_not_waiting(status: int, expected: str) -> None:
    async with _http(lambda _: httpx.Response(status)) as http:
        callback = DurableDecideCallback(http, DECIDE_URL, None)
        delivery = await callback.deliver(notice_from_payload(AZURE_NOTICE), DECISION)

    assert delivery == expected


async def test_azure_escapes_the_case_id_and_requires_the_placeholder() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(202)

    async with _http(handler) as http:
        callback = DurableDecideCallback(http, DECIDE_URL, None)
        await callback.deliver(ReviewNotice("azure", "case/../admin", "case/../admin"), DECISION)
        with pytest.raises(ValueError, match="case_id"):
            DurableDecideCallback(http, DECIDE_URL.replace("{case_id}", "x"), None)

    assert seen[0].url.raw_path == b"/api/reviews/case%2F..%2Fadmin"
    assert "x-functions-key" not in seen[0].headers


# ---------- AWS: SendTaskSuccess ----------


def _sfn() -> Any:
    return boto3.client(
        "stepfunctions",
        region_name="eu-west-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",  # Credenciales falsas: el Stubber no firma nada.
    )


async def test_aws_sends_task_success_with_the_decision() -> None:
    client = _sfn()
    with Stubber(client) as stub:
        stub.add_response(
            "send_task_success", {}, {"taskToken": "AQB-token", "output": json.dumps(BODY)}
        )
        delivery = await StepFunctionsCallback(client).deliver(
            notice_from_payload(AWS_NOTICE), DECISION
        )
        stub.assert_no_pending_responses()

    assert delivery is Delivery.DELIVERED


@pytest.mark.parametrize("code", ["TaskTimedOut", "TaskDoesNotExist", "InvalidToken"])
async def test_aws_task_no_longer_waiting(code: str) -> None:
    client = _sfn()
    with Stubber(client) as stub:
        stub.add_client_error("send_task_success", service_error_code=code)
        delivery = await StepFunctionsCallback(client).deliver(
            notice_from_payload(AWS_NOTICE), DECISION
        )

    assert delivery is Delivery.NOT_WAITING


async def test_aws_permission_errors_are_raised() -> None:
    client = _sfn()
    with Stubber(client) as stub:
        stub.add_client_error("send_task_success", service_error_code="AccessDeniedException")
        with pytest.raises(ClientError):
            await StepFunctionsCallback(client).deliver(notice_from_payload(AWS_NOTICE), DECISION)


# ---------- CLI ----------


class FakeCallback:
    def __init__(self, result: Delivery) -> None:
        self.result = result
        self.calls: list[tuple[ReviewNotice, ReviewDecision]] = []

    async def deliver(self, notice: ReviewNotice, decision: ReviewDecision) -> Delivery:
        self.calls.append((notice, decision))
        return self.result


async def test_cli_reads_the_notice_and_reports_the_delivery(tmp_path: Path) -> None:
    path = tmp_path / "aviso.json"
    path.write_text(json.dumps(AWS_NOTICE), encoding="utf-8")
    callback = FakeCallback(Delivery.DELIVERED)

    message = await deliver_decision(read_notice(str(path)), DECISION, callback)

    assert message == "case_eml_1: aprobación entregada a la espera de aws."
    assert callback.calls == [(ReviewNotice("aws", "case_eml_1", "AQB-token"), DECISION)]


async def test_cli_explains_a_closed_wait_and_rejects_bad_notices(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="ya no está abierta"):
        await deliver_decision(
            notice_from_payload(AZURE_NOTICE), DECISION, FakeCallback(Delivery.NOT_WAITING)
        )
    path = tmp_path / "aviso.json"
    path.write_text("no es json", encoding="utf-8")
    with pytest.raises(SystemExit, match="Aviso no válido"):
        read_notice(str(path))


async def test_azure_with_entra_sends_a_bearer_token_and_no_key() -> None:
    # 14 B.7: Entra ID delante de decide en lugar de la clave de función.
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(202)

    async def token() -> str:
        return "token-de-entra"

    async with _http(handler) as http:
        callback = DurableDecideCallback(http, DECIDE_URL, None, token)
        delivery = await callback.deliver(notice_from_payload(AZURE_NOTICE), DECISION)

    assert delivery is Delivery.DELIVERED
    [request] = seen
    assert request.headers["authorization"] == "Bearer token-de-entra"
    assert "x-functions-key" not in request.headers


async def test_azure_key_and_token_together_are_refused() -> None:
    async def token() -> str:
        return "token-de-entra"

    async with _http(lambda _: httpx.Response(202)) as http:
        with pytest.raises(ValueError, match="no las dos"):
            DurableDecideCallback(http, DECIDE_URL, SecretStr("clave"), token)


async def test_azure_without_the_role_is_an_error_not_a_finished_wait() -> None:
    # 403 de decide (token sin Reviews.Decide): no es "la espera ya terminó".
    async def token() -> str:
        return "token-sin-rol"

    async with _http(lambda _: httpx.Response(403)) as http:
        callback = DurableDecideCallback(http, DECIDE_URL, None, token)
        with pytest.raises(httpx.HTTPStatusError):
            await callback.deliver(notice_from_payload(AZURE_NOTICE), DECISION)


def _without_azure_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    # Como la imagen base, sin el extra azure: `import azure.identity` falla.
    monkeypatch.setitem(sys.modules, "azure.identity", None)


async def test_without_the_azure_extra_the_key_still_works(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _without_azure_identity(monkeypatch)
    # Sin el .env de quien ejecuta los tests: solo lo que se pasa aquí.
    settings = OrchestratorSettings(
        _env_file=None,
        review_azure_decide_url=DECIDE_URL,
        review_azure_function_key=SecretStr("clave"),
        review_azure_token_scope="",
    )

    async with open_review_callback("azure", settings) as callback:
        assert isinstance(callback, DurableDecideCallback)


async def test_without_the_azure_extra_the_token_fails_with_a_clear_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _without_azure_identity(monkeypatch)
    settings = OrchestratorSettings(
        _env_file=None,
        review_azure_decide_url=DECIDE_URL,
        review_azure_function_key=None,
        review_azure_token_scope="api://genaipocs-case-review/.default",
    )

    with pytest.raises(RuntimeError, match="extra azure"):
        async with open_review_callback("azure", settings):
            pass
