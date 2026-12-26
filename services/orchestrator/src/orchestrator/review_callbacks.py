"""Consola de operaciones (9.P4): devolver una decisión a la espera con SLA de cada nube.

Cada nube avisa por `case.review_requests` con una forma distinta de contestar:

- GCP (Workflows, 9.G5): `callback_url` → POST autenticado (token de acceso de ADC).
- AWS (Step Functions, 9.P1): `task_token` → `SendTaskSuccess` (política `case-reviewer`).
- Azure (Durable Functions, 9.P2): `instance_id` + `event_name` → POST a `decide` con la clave
  de función.

`ReviewCallbackPort` las iguala: entregada o **ya no espera** (plazo vencido, ya decidida o
desconocida), para que la consola responda lo mismo en las tres. Nada se valida aquí: la decisión
la valida el dominio (`ReviewHandler`) cuando vuelve por `case.reviews`.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal, Protocol
from urllib.parse import quote, urlsplit

import httpx
from pydantic import SecretStr

from orchestrator.review import ReviewDecision
from orchestrator.settings import OrchestratorSettings

type Cloud = Literal["gcp", "aws", "azure"]
type TokenProvider = Callable[[], Awaitable[str]]

# Único destino al que se manda un token de Google: el aviso viaja por una cola y quien lo pega
# en la consola podría haberlo alterado (el token valdría para cualquier API del proyecto).
WORKFLOWS_CALLBACK_HOST = "workflowexecutions.googleapis.com"
# Errores de SendTaskSuccess que significan "la tarea ya no espera".
_SFN_NOT_WAITING = {"TaskTimedOut", "TaskDoesNotExist", "InvalidToken"}


class Delivery(StrEnum):
    DELIVERED = "delivered"
    NOT_WAITING = "not_waiting"


@dataclass(frozen=True, slots=True)
class ReviewNotice:
    """Lo que operaciones necesita del aviso: el caso y cómo contestar en su nube."""

    cloud: Cloud
    case_id: str
    # URL del callback (GCP), token de la tarea (AWS) o el propio case_id (Azure).
    handle: str


class ReviewCallbackPort(Protocol):
    async def deliver(self, notice: ReviewNotice, decision: ReviewDecision) -> Delivery: ...


def notice_from_payload(payload: Mapping[str, Any]) -> ReviewNotice:
    """Reconoce la nube por la forma del aviso. ValueError si no es un aviso válido."""
    case_id = payload.get("case_id")
    if not isinstance(case_id, str) or not case_id:
        raise ValueError("El aviso no trae case_id.")
    if isinstance(url := payload.get("callback_url"), str):
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname != WORKFLOWS_CALLBACK_HOST:
            raise ValueError(f"callback_url debe ser https://{WORKFLOWS_CALLBACK_HOST}/...")
        return ReviewNotice("gcp", case_id, url)
    if isinstance(token := payload.get("task_token"), str) and token:
        return ReviewNotice("aws", case_id, token)
    if isinstance(payload.get("instance_id"), str) and isinstance(payload.get("event_name"), str):
        return ReviewNotice("azure", case_id, case_id)
    raise ValueError("Aviso sin callback_url (GCP), task_token (AWS) ni instance_id (Azure).")


def decision_body(decision: ReviewDecision) -> dict[str, Any]:
    return {"reviewer": decision.reviewer, "approve": decision.approve, "note": decision.note}


class WorkflowsCallback:
    """GCP: POST al endpoint de callback (permiso `workflows.callbacks.send`)."""

    def __init__(self, http: httpx.AsyncClient, token: TokenProvider) -> None:
        self._http = http
        self._token = token

    async def deliver(self, notice: ReviewNotice, decision: ReviewDecision) -> Delivery:
        if urlsplit(notice.handle).hostname != WORKFLOWS_CALLBACK_HOST:
            raise ValueError("Callback fuera de Workflows: no se envía el token.")
        response = await self._http.post(
            notice.handle,
            json=decision_body(decision),
            headers={"Authorization": f"Bearer {await self._token()}"},
        )
        # 404: la ejecución ya terminó (decidida o vencida). 429: ya recibió otra decisión que
        # aún no ha procesado y rechaza esta.
        if response.status_code in {404, 429}:
            return Delivery.NOT_WAITING
        response.raise_for_status()
        return Delivery.DELIVERED


class StepFunctionsCallback:
    """AWS: `SendTaskSuccess` con el token (la API no admite recurso: la llave es el token)."""

    def __init__(self, client: Any) -> None:
        self._client = client

    async def deliver(self, notice: ReviewNotice, decision: ReviewDecision) -> Delivery:
        from botocore.exceptions import ClientError

        try:
            await asyncio.to_thread(
                self._client.send_task_success,
                taskToken=notice.handle,
                output=json.dumps(decision_body(decision)),
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in _SFN_NOT_WAITING:
                return Delivery.NOT_WAITING
            raise
        return Delivery.DELIVERED


class DurableDecideCallback:
    """Azure: POST a la función `decide` (9.P2), que hace `raise_event` si la espera sigue abierta.

    La URL sale de la configuración (output `case_review.decide_url` de Terraform), no del aviso:
    la clave de función nunca va a un destino que venga de la cola.

    Con Entra ID delante (14 B.7), un token de la aplicación `genaipocs-case-review` en lugar de la
    clave: `ORCHESTRATOR__REVIEW_AZURE_TOKEN_SCOPE`. Las dos a la vez, no: sería ambiguo cuál vale.
    """

    def __init__(
        self,
        http: httpx.AsyncClient,
        decide_url: str,
        function_key: SecretStr | None,
        token: TokenProvider | None = None,
    ) -> None:
        if "{case_id}" not in decide_url:
            raise ValueError("ORCHESTRATOR__REVIEW_AZURE_DECIDE_URL debe llevar {case_id}.")
        if function_key is not None and token is not None:
            raise ValueError("O clave de función o token de Entra ID para decide, no las dos.")
        self._http = http
        self._decide_url = decide_url
        self._key = function_key
        self._token = token

    async def deliver(self, notice: ReviewNotice, decision: ReviewDecision) -> Delivery:
        url = self._decide_url.replace("{case_id}", quote(notice.case_id, safe=""))
        headers: dict[str, str] = {}
        if self._token is not None:
            headers["Authorization"] = f"Bearer {await self._token()}"
        elif self._key is not None:
            headers["x-functions-key"] = self._key.get_secret_value()
        response = await self._http.post(url, json=decision_body(decision), headers=headers)
        # 404: no hay espera para el caso; 409: ya terminó (decidida o vencida).
        if response.status_code in {404, 409}:
            return Delivery.NOT_WAITING
        response.raise_for_status()
        return Delivery.DELIVERED


def _azure_access_token(scope: str) -> TokenProvider:
    """Token de Entra ID para `decide` con las credenciales del entorno: la identidad gestionada
    del orquestador en Azure o la CLI de quien opera en local (14 B.7). Import tardío:
    `azure-identity` solo viene con el extra `azure` (la imagen de la variante de Azure); sin él,
    la clave de función sigue funcionando y solo falla, con un error claro, quien pide el token."""
    try:
        from azure.identity import DefaultAzureCredential
    except ImportError as error:
        raise RuntimeError(
            "ORCHESTRATOR__REVIEW_AZURE_TOKEN_SCOPE necesita azure-identity: instala el extra "
            "azure del orquestador (o usa la imagen azure-*)."
        ) from error

    credential = DefaultAzureCredential()

    async def token() -> str:
        return (await asyncio.to_thread(credential.get_token, scope)).token

    return token


def _google_access_token() -> TokenProvider:
    from google.auth.transport.requests import Request

    from genaipocs_core.adapters.gcp_auth import CLOUD_PLATFORM_SCOPE, gcp_credentials
    from genaipocs_core.config import get_settings

    async def token() -> str:
        def refresh() -> str:
            import google.auth

            credentials = gcp_credentials(get_settings().gcp)
            if credentials is None:
                credentials, _ = google.auth.default(scopes=[CLOUD_PLATFORM_SCOPE])
            credentials.refresh(Request())  # type: ignore[no-untyped-call]
            return str(credentials.token)

        return await asyncio.to_thread(refresh)

    return token


@asynccontextmanager
async def open_review_callback(
    cloud: Cloud, settings: OrchestratorSettings
) -> AsyncIterator[ReviewCallbackPort]:
    """El adaptador de la nube del aviso, con credenciales del entorno (sin claves salvo la de
    función de Azure, que llega como secreto)."""
    if cloud == "aws":
        import boto3

        client = boto3.client(
            "stepfunctions",
            region_name=settings.review_aws_region,
            endpoint_url=settings.review_aws_endpoint_url,
        )
        yield StepFunctionsCallback(client)
        return
    async with httpx.AsyncClient(timeout=settings.review_timeout_s) as http:
        if cloud == "gcp":
            yield WorkflowsCallback(http, _google_access_token())
        else:
            scope = settings.review_azure_token_scope
            yield DurableDecideCallback(
                http,
                settings.review_azure_decide_url,
                settings.review_azure_function_key,
                _azure_access_token(scope) if scope else None,
            )
