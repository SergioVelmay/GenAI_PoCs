"""OAuth saliente (3LO) en el gateway propio (pasada 6.P3, carril B).

Una tool que llama a la API de un tercero **en nombre del cliente y con su consentimiento**. No es
el token exchange de la 6.4 (OBO): el partner tiene su propio IdP y no confía en el nuestro, así
que el cliente tiene que autorizar a Genaipocs una vez en la web del partner (authorization code
+ PKCE). El gateway guarda el token en un **almacén de tokens** y la tool no ve nunca un secreto.

Flujo (MCP 2026-07-28, SEP-2322; FastMCP 4.1 lo implementa con el patrón *guard*):

1. `get_partner_points` sin token del cliente → devuelve un `InputRequiredResult` con una
   **elicitación por URL** (`<gateway>/oauth/partner/authorize/<id>`), no un error.
2. El cliente MCP enseña la URL; el usuario la abre, el gateway le redirige al partner con
   `state` y el reto PKCE, y el usuario autoriza.
3. El partner vuelve a `<gateway>/oauth/partner/callback` con el código; el gateway lo cambia por
   el token (con el `code_verifier`) y lo guarda para ese cliente.
4. El cliente MCP repite la llamada y la tool ya responde. Si el partner devuelve 401 (token
   revocado o caducado), se borra y se vuelve a pedir el consentimiento.

En la nube, el mismo papel: AgentCore Identity (token vault + `AUTHORIZATION_CODE`), credential
manager de APIM (conexiones por usuario) y Agent Identity (auth provider 3LO).
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx
import mcp_types as mt
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_context
from mcp_types import ToolAnnotations
from pydantic import BaseModel
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from genaipocs_core.config import McpPartnerSettings

logger = logging.getLogger(__name__)

PROVIDER = "partner"
TOOL_NAME = "get_partner_points"


class TokenVault(Protocol):
    """Tokens de terceros por (cliente, proveedor). En la nube: el token vault de AgentCore
    Identity, las conexiones del credential manager de APIM o Agent Identity."""

    async def get(self, subject: str, provider: str) -> str | None: ...

    async def put(self, subject: str, provider: str, token: str, expires_in_s: int) -> None: ...

    async def delete(self, subject: str, provider: str) -> None: ...


class InMemoryTokenVault:
    """Solo local: se pierde al reiniciar (el cliente vuelve a autorizar)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._tokens: dict[tuple[str, str], tuple[str, float]] = {}
        self._clock = clock

    async def get(self, subject: str, provider: str) -> str | None:
        entry = self._tokens.get((subject, provider))
        if entry is None or entry[1] <= self._clock():
            return None
        return entry[0]

    async def put(self, subject: str, provider: str, token: str, expires_in_s: int) -> None:
        self._tokens[(subject, provider)] = (token, self._clock() + expires_in_s)

    async def delete(self, subject: str, provider: str) -> None:
        self._tokens.pop((subject, provider), None)


@dataclass(frozen=True, slots=True)
class _Pending:
    subject: str
    state: str
    verifier: str
    expires_at: float


class PartnerAuthorizer:
    """Authorization code + PKCE contra el partner, con el `state` atado al cliente."""

    def __init__(
        self,
        settings: McpPartnerSettings,
        vault: TokenVault,
        http: httpx.AsyncClient,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._settings = settings
        self._vault = vault
        self._http = http
        self._clock = clock
        self._by_elicitation: dict[str, _Pending] = {}
        self._by_state: dict[str, _Pending] = {}

    def start(self, subject: str) -> str:
        """Abre una autorización para `subject` y devuelve el id de la elicitación."""
        self._expire()
        pending = _Pending(
            subject=subject,
            state=secrets.token_urlsafe(24),
            verifier=secrets.token_urlsafe(48),
            expires_at=self._clock() + self._settings.authorization_ttl_s,
        )
        elicitation_id = secrets.token_urlsafe(16)
        self._by_elicitation[elicitation_id] = pending
        self._by_state[pending.state] = pending
        return elicitation_id

    def elicitation_url(self, elicitation_id: str) -> str:
        # La URL que ve el usuario es del gateway (corta y caduca); no lleva el `state` del partner.
        return f"{self._settings.public_url.rstrip('/')}/oauth/partner/authorize/{elicitation_id}"

    def partner_url(self, elicitation_id: str) -> str | None:
        self._expire()
        pending = self._by_elicitation.get(elicitation_id)
        if pending is None:
            return None
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(pending.verifier.encode("ascii")).digest()
        ).rstrip(b"=")
        query = urlencode(
            {
                "response_type": "code",
                "client_id": self._settings.client_id,
                "redirect_uri": self._settings.redirect_url,
                "scope": self._settings.scopes,
                "state": pending.state,
                "code_challenge": challenge.decode("ascii"),
                "code_challenge_method": "S256",
            }
        )
        return f"{self._settings.authorize_url}?{query}"

    async def complete(self, state: str, code: str) -> str:
        """Cambia el código por el token y lo guarda. Devuelve el cliente; `ValueError` si no."""
        self._expire()
        pending = self._by_state.pop(state, None)  # Un `state`, un solo uso.
        if pending is None:
            raise ValueError("state desconocido o caducado")
        self._by_elicitation = {k: v for k, v in self._by_elicitation.items() if v.state != state}
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self._settings.redirect_url,
            "client_id": self._settings.client_id,
            "code_verifier": pending.verifier,
        }
        secret = self._settings.client_secret.get_secret_value()
        if secret:
            form["client_secret"] = secret
        response = await self._http.post(self._settings.token_url, data=form)
        if response.status_code != 200:
            raise ValueError(f"el partner rechazó el código ({response.status_code})")
        body: dict[str, Any] = response.json()
        await self._vault.put(
            pending.subject, PROVIDER, str(body["access_token"]), int(body.get("expires_in", 3600))
        )
        return pending.subject

    def _expire(self) -> None:
        now = self._clock()
        self._by_elicitation = {k: v for k, v in self._by_elicitation.items() if v.expires_at > now}
        self._by_state = {k: v for k, v in self._by_state.items() if v.expires_at > now}


class PartnerPoints(BaseModel):
    member_id: str
    points: int
    tier: str


def register_partner_tool(
    gateway: FastMCP[Any],
    *,
    settings: McpPartnerSettings,
    vault: TokenVault,
    http: httpx.AsyncClient,
    subject: Callable[[], str | None],
) -> PartnerAuthorizer:
    """Añade al gateway la tool del partner y las dos rutas del flujo OAuth."""
    authorizer = PartnerAuthorizer(settings, vault, http)

    def consent_required(customer: str) -> mt.InputRequiredResult:
        elicitation_id = authorizer.start(customer)
        return mt.InputRequiredResult(
            input_requests={
                PROVIDER: mt.ElicitRequest(
                    params=mt.ElicitRequestURLParams(
                        message=(
                            "Para consultar tus puntos, vincula tu cuenta del programa del "
                            "partner (se abre su web y autorizas a Genaipocs una vez)."
                        ),
                        url=authorizer.elicitation_url(elicitation_id),
                        elicitation_id=elicitation_id,
                    )
                )
            }
        )

    @gateway.tool(
        name=TOOL_NAME,
        description=(
            "Puntos del cliente en el programa de fidelización de un organizador partner. La "
            "primera vez pide al cliente que vincule su cuenta del partner."
        ),
        annotations=ToolAnnotations(
            readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True
        ),
    )
    async def get_partner_points() -> PartnerPoints | mt.InputRequiredResult:
        customer = subject()
        if customer is None:
            raise ToolError("Petición no autenticada.")
        token = await vault.get(customer, PROVIDER)
        if token is None:
            # Segunda vuelta: si el cliente no aceptó, no se le vuelve a preguntar en bucle.
            answer = (get_context().input_responses or {}).get(PROVIDER)
            if answer is not None and getattr(answer, "action", None) != "accept":
                raise ToolError("El cliente no ha vinculado su cuenta del partner.")
            return consent_required(customer)
        response = await http.get(
            f"{settings.api_url.rstrip('/')}/v1/me/points",
            headers={"Authorization": f"Bearer {token}"},
        )
        if response.status_code == 401:  # Revocado o caducado en el partner: otra vez.
            await vault.delete(customer, PROVIDER)
            return consent_required(customer)
        if response.status_code != 200:
            raise ToolError(f"El partner no responde ({response.status_code}).")
        return PartnerPoints.model_validate(response.json())

    @gateway.custom_route(
        "/oauth/partner/authorize/{elicitation_id}", methods=["GET"], include_in_schema=False
    )
    async def authorize(request: Request) -> Response:
        url = authorizer.partner_url(request.path_params["elicitation_id"])
        if url is None:
            return HTMLResponse("<p>El enlace ha caducado: vuelve a pedirlo.</p>", status_code=404)
        return RedirectResponse(url, status_code=302)

    @gateway.custom_route("/oauth/partner/callback", methods=["GET"], include_in_schema=False)
    async def callback(request: Request) -> Response:
        params = request.query_params
        if "error" in params or "code" not in params:
            return HTMLResponse("<p>No se ha vinculado la cuenta.</p>", status_code=400)
        try:
            customer = await authorizer.complete(params.get("state", ""), params["code"])
        except ValueError as exc:
            logger.warning("partner_link_failed %s", exc)
            return HTMLResponse("<p>No se ha podido vincular la cuenta.</p>", status_code=400)
        logger.info("partner_linked caller=%s", customer)
        return HTMLResponse("<p>Cuenta vinculada. Vuelve a la conversación.</p>")

    return authorizer
