"""Gateway MCP → servidores privados en Cloud Run (15.4): dos tokens por llamada, sin red.

`Authorization` lleva el JWT de `signJwt` (lo valida el servidor) y `X-Serverless-Authorization`,
un ID token de Google (lo valida Cloud Run). El `ProxyClient` de FastMCP reenvía las cabeceras
entrantes, incluida la segunda (el `Client` que usa hoy el gateway, no): se sustituye siempre.
"""

from __future__ import annotations

import base64
import json
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from fastmcp import Client, FastMCP
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.server.auth.providers.jwt import RSAKeyPair
from fastmcp.server.providers.proxy import ProxyClient
from fastmcp.utilities.tests import ASGIServer, asgi_server
from starlette.middleware import Middleware
from starlette.types import ASGIApp, Receive, Scope, Send

from genaipocs_core.config import GcpSettings, McpSettings, Settings
from genaipocs_mcp.__main__ import _connector
from genaipocs_mcp.auth import StrictJWTVerifier
from genaipocs_mcp.gateway import create_gateway
from genaipocs_mcp.gcp import (
    CloudRunAuth,
    TokenExchangeError,
    cloud_run_audience,
    server_auth,
)

CATALOG = "https://genaipocs-dev-mcp-catalog-123456789012.europe-west4.run.app"
TICKETING = "https://genaipocs-dev-mcp-ticketing-123456789012.europe-west4.run.app"
SERVER_JWT = "jwt.de.signjwt"


def _id_token(audience: str, *, exp: float | None = None) -> str:
    def part(data: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")

    claims = {"aud": audience, "exp": exp or time.time() + 3600}
    return f"{part({'alg': 'RS256'})}.{part(claims)}.firma"


class RecordHeaders:
    """Lo que le llega al servidor en cada petición HTTP."""

    def __init__(self, app: ASGIApp, seen: list[dict[str, str]]) -> None:
        self._app = app
        self._seen = seen

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            self._seen.append({k.decode(): v.decode() for k, v in scope["headers"]})
        await self._app(scope, receive, send)


class FixedExchanger:
    async def exchange(self, **_: Any) -> str:
        return SERVER_JWT


@asynccontextmanager
async def _gateway(
    auth: CloudRunAuth,
    seen: list[dict[str, str]],
    keys: RSAKeyPair,
    client_type: type[Client[Any]] = Client,
) -> AsyncIterator[ASGIServer]:
    upstream: FastMCP[Any] = FastMCP("catalog")

    @upstream.tool
    def get_event(event_id: str) -> str:
        return event_id

    record = Middleware(RecordHeaders, seen=seen)
    async with asgi_server(upstream, middleware=[record]) as server:
        gateway = create_gateway(
            ["catalog"],
            settings=McpSettings(auth="jwt"),
            connect=lambda _name, _token: client_type(server.transport(auth=auth)),
            exchanger=FixedExchanger(),
            auth=StrictJWTVerifier(public_key=keys.public_key, issuer="idp", audience="gw"),
            requests_per_second=50.0,
        )
        async with asgi_server(gateway) as running:
            yield running


def _user_token(keys: RSAKeyPair) -> str:
    return keys.create_token(subject="cus_1", issuer="idp", audience="gw", scopes=["catalog:read"])


@pytest.mark.parametrize("client_type", [Client, ProxyClient])
async def test_incoming_serverless_header_never_reaches_the_server(
    client_type: type[Client[Any]],
) -> None:
    seen: list[dict[str, str]] = []
    keys = RSAKeyPair.generate()
    mine = _id_token(CATALOG)

    async def source() -> str:
        return mine

    async with (
        _gateway(CloudRunAuth(SERVER_JWT, source), seen, keys, client_type) as running,
        running.client(
            auth=_user_token(keys),
            headers={"X-Serverless-Authorization": "Bearer falsa", "X-Trace": "abc"},
        ) as client,
    ):
        result = await client.call_tool("get_event", {"event_id": "evt_1"})

    assert not result.is_error
    assert seen
    assert {h["x-serverless-authorization"] for h in seen} == {f"Bearer {mine}"}
    assert {h["authorization"] for h in seen} == {f"Bearer {SERVER_JWT}"}
    # `ProxyClient` sí reenvía lo que entra: el caso en el que no bastaría con añadir la nuestra.
    assert any(h.get("x-trace") == "abc" for h in seen) == (client_type is ProxyClient)


async def test_without_id_token_the_call_fails_and_nothing_leaks(
    caplog: pytest.LogCaptureFixture,
) -> None:
    seen: list[dict[str, str]] = []
    keys = RSAKeyPair.generate()

    async def source() -> str:
        raise RuntimeError("respuesta del servidor de metadatos: secreto-123")

    async with (
        _gateway(CloudRunAuth(SERVER_JWT, source), seen, keys) as running,
        running.client(auth=_user_token(keys)) as client,
    ):
        with caplog.at_level(logging.DEBUG):
            result = await client.call_tool(
                "get_event", {"event_id": "evt_1"}, raise_on_error=False
            )

    assert result.is_error
    assert seen == []  # Nunca se llama sin él.
    assert "secreto-123" not in caplog.text + str(result.content)
    assert SERVER_JWT not in caplog.text + str(result.content)


@pytest.mark.parametrize("value", [RuntimeError("secreto-123"), ""])
async def test_missing_id_token_is_a_typed_error(value: Exception | str) -> None:
    import httpx2

    async def source() -> str:
        if isinstance(value, Exception):
            raise value
        return value

    flow = CloudRunAuth(SERVER_JWT, source).async_auth_flow(httpx2.Request("POST", CATALOG))
    with pytest.raises(TokenExchangeError, match="Sin ID token") as error:
        await anext(flow)
    assert "secreto-123" not in str(error.value)
    assert SERVER_JWT not in str(error.value)


@pytest.mark.parametrize(
    ("url", "audience"),
    [
        (f"{CATALOG}/mcp", CATALOG),
        ("http://127.0.0.1:8101/mcp", None),
        ("http://catalog.run.app/mcp", None),  # Un token de Google nunca va en claro.
        ("https://mcp.genaipocs.internal/catalog", None),  # Apigee.
        ("https://run.app.example.com/mcp", None),
        ("https://catalogrun.app/mcp", None),
    ],
)
def test_only_cloud_run_hosts_get_a_google_token(url: str, audience: str | None) -> None:
    assert cloud_run_audience(url) == audience


async def test_one_cached_token_per_server_with_its_own_origin() -> None:
    fetched: list[str] = []

    def fetch(audience: str) -> str:
        fetched.append(audience)
        return _id_token(audience)

    auth = server_auth(
        {
            "catalog": f"{CATALOG}/mcp",
            "ticketing": f"{TICKETING}/mcp",
            "refunds": "https://mcp.genaipocs.internal/refunds",
        },
        fetch,
    )

    import httpx2

    for name in ("catalog", "ticketing", "catalog"):
        credential = auth(name, SERVER_JWT)
        assert isinstance(credential, CloudRunAuth)
        await anext(credential.async_auth_flow(httpx2.Request("POST", CATALOG)))
    assert fetched == [CATALOG, TICKETING]  # Origen del servicio, sin /mcp; uno por servidor.
    assert auth("refunds", SERVER_JWT) == SERVER_JWT


def _transport_auth(client: Client[Any]) -> object:
    assert isinstance(client.transport, StreamableHttpTransport)
    return client.transport.auth


@pytest.mark.parametrize("exchanger", ["dev", "entra", "gcp"])
def test_connector_adds_the_id_token_only_with_the_gcp_exchanger(exchanger: Any) -> None:
    settings = Settings(
        _env_file=None,
        mcp=McpSettings(
            exchanger=exchanger,
            servers={"catalog": f"{CATALOG}/mcp", "ticketing": "http://127.0.0.1:8102/mcp"},
        ),
        gcp=GcpSettings(),
    )
    connect = _connector(settings)

    assert isinstance(_transport_auth(connect("catalog", "t")), CloudRunAuth) == (
        exchanger == "gcp"
    )
    assert not isinstance(_transport_auth(connect("ticketing", "t")), CloudRunAuth)
