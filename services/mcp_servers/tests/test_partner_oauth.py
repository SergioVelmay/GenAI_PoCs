"""Pasada 6.P3: OAuth saliente (3LO) del gateway contra un partner simulado (sin red ni nube).

El "navegador" del cliente se simula con dos clientes HTTP en proceso: uno contra el gateway
(URL de la elicitación y callback) y otro contra el partner (consentimiento).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import httpx
import mcp_types as mt
import pytest
from fastmcp.client.elicitation import ElicitResult
from fastmcp.utilities.tests import ASGIServer, asgi_server

from genaipocs_core.config import McpPartnerSettings, McpSettings
from genaipocs_mcp.auth import GATEWAY_SCOPES, DevTokenIssuer, jwt_auth
from genaipocs_mcp.gateway import DevTokenExchanger, create_gateway
from genaipocs_mcp.partner_sim import PartnerState, create_partner_app, pkce_challenge
from genaipocs_mcp.third_party import PROVIDER, InMemoryTokenVault, PartnerAuthorizer

PARTNER = McpPartnerSettings(enabled=True)


@pytest.fixture
def issuer(tmp_path: Path) -> DevTokenIssuer:
    return DevTokenIssuer.load_or_create(tmp_path / "key.pem", issuer="https://auth.test")


@pytest.fixture
def partner_http() -> httpx.AsyncClient:
    app = create_partner_app(redirect_uris=[PARTNER.redirect_url], state=PartnerState())
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8110"
    )


@asynccontextmanager
async def _gateway(
    tmp_path: Path, partner_http: httpx.AsyncClient, vault: InMemoryTokenVault
) -> AsyncIterator[ASGIServer]:
    settings = McpSettings(
        auth="jwt",
        issuer="https://auth.test",
        public_key_file=str(tmp_path / "key.pub"),
        partner=PARTNER,
    )
    issuer = DevTokenIssuer.load_or_create(tmp_path / "key.pem", issuer="https://auth.test")
    gateway = create_gateway(
        [],  # Sin servidores MCP: solo la tool del partner.
        settings=settings,
        connect=lambda name, token: None,  # type: ignore[arg-type,return-value]
        exchanger=DevTokenExchanger(issuer),
        auth=jwt_auth(settings, "gateway", public_url="http://127.0.0.1", scopes=GATEWAY_SCOPES),
        partner_vault=vault,
        partner_http=partner_http,
    )
    async with asgi_server(gateway) as running:
        yield running


def _token(issuer: DevTokenIssuer, customer: str = "cus_1") -> str:
    return issuer.mint(
        subject=customer, audience="api://genaipocs-mcp/gateway", scopes=GATEWAY_SCOPES
    )


class Browser:
    """El usuario: abre la URL de la elicitación, autoriza en el partner y vuelve al gateway."""

    def __init__(
        self, gateway: ASGIServer, partner: httpx.AsyncClient, *, action: str = "allow"
    ) -> None:
        self._gateway = gateway
        self._partner = partner
        self.action = action
        self.urls: list[str] = []
        self.callback_status: int | None = None

    async def __call__(
        self, message: str, response_type: Any, params: Any, context: Any
    ) -> ElicitResult[Any]:
        assert isinstance(params, mt.ElicitRequestURLParams)
        self.urls.append(params.url)
        async with self._gateway.http_client() as gw:
            start = await gw.get(urlsplit(params.url).path)
            assert start.status_code == 302
            authorize = urlsplit(start.headers["location"])
            query = dict(parse_qsl(authorize.query))
            page = await self._partner.get(authorize.path, params=query)
            assert page.status_code == 200
            consent = await self._partner.post(
                authorize.path,
                data={**query, "member_id": "mem_0001", "action": self.action},
            )
            back = urlsplit(consent.headers["location"])
            callback = await gw.get(f"{back.path}?{back.query}")
            self.callback_status = callback.status_code
        accepted = self.action == "allow"
        return ElicitResult(action="accept" if accepted else "decline")


async def test_first_call_asks_for_consent_and_the_retry_answers(
    tmp_path: Path, issuer: DevTokenIssuer, partner_http: httpx.AsyncClient
) -> None:
    vault = InMemoryTokenVault()
    async with _gateway(tmp_path, partner_http, vault) as running:
        browser = Browser(running, partner_http)
        async with running.client(auth=_token(issuer), elicitation_handler=browser) as client:
            tools = {t.name for t in await client.list_tools()}
            first = await client.call_tool("get_partner_points", {})
            second = await client.call_tool("get_partner_points", {})

    assert "get_partner_points" in tools
    assert first.structured_content == {"member_id": "mem_0001", "points": 1250, "tier": "gold"}
    assert second.structured_content == first.structured_content
    # Una sola autorización: la segunda llamada usa el token guardado.
    assert len(browser.urls) == 1 and browser.callback_status == 200
    assert browser.urls[0].startswith(f"{PARTNER.public_url}/oauth/partner/authorize/")
    assert await vault.get("cus_1", PROVIDER) is not None


async def test_declined_consent_ends_with_an_error_not_a_loop(
    tmp_path: Path, issuer: DevTokenIssuer, partner_http: httpx.AsyncClient
) -> None:
    async with _gateway(tmp_path, partner_http, InMemoryTokenVault()) as running:
        browser = Browser(running, partner_http, action="deny")
        async with running.client(auth=_token(issuer), elicitation_handler=browser) as client:
            result = await client.call_tool("get_partner_points", {}, raise_on_error=False)

    assert result.is_error
    assert "no ha vinculado" in str(result.content)
    assert len(browser.urls) == 1 and browser.callback_status == 400


async def test_revoked_token_is_dropped_and_consent_asked_again(
    tmp_path: Path, issuer: DevTokenIssuer, partner_http: httpx.AsyncClient
) -> None:
    vault = InMemoryTokenVault()
    await vault.put("cus_1", PROVIDER, "token-revocado", 3600)
    async with _gateway(tmp_path, partner_http, vault) as running:
        browser = Browser(running, partner_http)
        async with running.client(auth=_token(issuer), elicitation_handler=browser) as client:
            result = await client.call_tool("get_partner_points", {})

    assert result.structured_content is not None
    assert result.structured_content["points"] == 1250
    assert len(browser.urls) == 1
    assert await vault.get("cus_1", PROVIDER) != "token-revocado"


async def test_each_customer_links_only_their_own_account(
    tmp_path: Path, issuer: DevTokenIssuer, partner_http: httpx.AsyncClient
) -> None:
    vault = InMemoryTokenVault()
    async with _gateway(tmp_path, partner_http, vault) as running:
        browser = Browser(running, partner_http)
        async with running.client(
            auth=_token(issuer, "cus_1"), elicitation_handler=browser
        ) as client:
            await client.call_tool("get_partner_points", {})

    assert await vault.get("cus_1", PROVIDER) is not None
    assert await vault.get("cus_2", PROVIDER) is None


async def test_callback_rejects_unknown_or_reused_state(
    tmp_path: Path, partner_http: httpx.AsyncClient
) -> None:
    async with (
        _gateway(tmp_path, partner_http, InMemoryTokenVault()) as running,
        running.http_client() as gw,
    ):
        forged = await gw.get("/oauth/partner/callback?code=abc&state=inventado")
        expired = await gw.get("/oauth/partner/authorize/no-existe")

    assert forged.status_code == 400
    assert expired.status_code == 404


async def test_authorization_link_expires(partner_http: httpx.AsyncClient) -> None:
    now = [0.0]
    authorizer = PartnerAuthorizer(
        PARTNER, InMemoryTokenVault(), partner_http, clock=lambda: now[0]
    )
    elicitation = authorizer.start("cus_1")
    assert authorizer.partner_url(elicitation) is not None

    now[0] = PARTNER.authorization_ttl_s + 1.0

    assert authorizer.partner_url(elicitation) is None


async def test_partner_rejects_a_wrong_pkce_verifier_and_code_reuse(
    partner_http: httpx.AsyncClient,
) -> None:
    query = {
        "client_id": PARTNER.client_id,
        "redirect_uri": PARTNER.redirect_url,
        "scope": "points:read",
        "state": "s1",
        "code_challenge": pkce_challenge("verificador-correcto-" + "x" * 30),
    }
    consent = await partner_http.post(
        "/oauth/authorize", data={**query, "member_id": "mem_0001", "action": "allow"}
    )
    code = dict(parse_qsl(urlsplit(consent.headers["location"]).query))["code"]
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": PARTNER.redirect_url,
        "client_id": PARTNER.client_id,
        "code_verifier": "otro-verificador",
    }

    wrong = await partner_http.post("/oauth/token", data=form)
    reused = await partner_http.post(
        "/oauth/token", data={**form, "code_verifier": "verificador-correcto-" + "x" * 30}
    )

    assert wrong.status_code == 400  # El código se consume aunque falle: no hay segundo intento.
    assert reused.status_code == 400


async def test_partner_never_redirects_to_an_unregistered_uri(
    partner_http: httpx.AsyncClient,
) -> None:
    page = await partner_http.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": PARTNER.client_id,
            "redirect_uri": "https://atacante.example/callback",
            "code_challenge": "x",
            "code_challenge_method": "S256",
        },
    )

    assert page.status_code == 400
    assert "location" not in page.headers


def test_openapi_matches_the_gateway_tool_and_the_simulator() -> None:
    # La misma descripción alimenta AgentCore (target OpenAPI) y APIM: no puede desalinearse
    # de la tool del carril B ni de lo que sirve el partner.
    import json

    from genaipocs_mcp.contracts import CONTRACTS_DIR
    from genaipocs_mcp.third_party import TOOL_NAME, PartnerPoints

    spec = json.loads((CONTRACTS_DIR / "partner_openapi.json").read_text(encoding="utf-8"))
    contract = json.loads((CONTRACTS_DIR / "partner.json").read_text(encoding="utf-8"))
    operation = spec["paths"]["/v1/me/points"]["get"]
    schema = operation["responses"]["200"]["content"]["application/json"]["schema"]

    assert operation["operationId"] == TOOL_NAME == contract["tools"][0]["name"]
    assert operation["description"] == contract["tools"][0]["description"]
    assert set(schema["properties"]) == set(PartnerPoints.model_fields)
    assert operation["security"] == [{"partnerOAuth": [PARTNER.scopes]}]
