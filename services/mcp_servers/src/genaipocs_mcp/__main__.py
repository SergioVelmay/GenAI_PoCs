"""Arranca un servidor MCP con transporte Streamable HTTP (endpoint `/mcp`).

    uv run python -m genaipocs_mcp catalog                 # http://127.0.0.1:8101/mcp
    uv run python -m genaipocs_mcp refunds --port 8103
    uv run python -m genaipocs_mcp gateway                 # 8100: los tres tras un endpoint
    uv run python -m genaipocs_mcp partner-sim             # 8110: partner simulado (6.P3)

Modos (MCP__AUTH):
- "jwt": resource server OAuth 2.1. En local, con el emisor de desarrollo:
      $env:MCP__AUTH="jwt"; $env:MCP__PUBLIC_KEY_FILE=".secrets/mcp-dev-key.pub"
  En la nube, MCP__JWKS_URI + MCP__ISSUER de Entra ID o Cognito.
- "none": identidad fija MCP__DEV_CUSTOMER_ID. Solo se admite con ENVIRONMENT=local.

Gateway en GCP (fase 6.G2): MCP__EXCHANGER=gcp firma el token de cada servidor con
MCP__SIGNER_SERVICE_ACCOUNT (`signJwt`) y MCP__GATEWAY_AUTH__* valida el ID token de Identity
Platform del usuario (ver `genaipocs_mcp.gcp`).

Gateway en AWS (fase 13.7): MCP__EXCHANGER=aws pide el token de cada servidor a STS con el rol de la
tarea y los servidores solo aceptan ese rol, MCP__GATEWAY_ROLE_ARN (ver `genaipocs_mcp.aws`).
"""

from __future__ import annotations

import argparse
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastmcp import Client, FastMCP

from genaipocs_core.adapters.otel import setup_observability
from genaipocs_core.adapters.ticketing_http import HttpTicketingClient
from genaipocs_core.config import Settings, get_settings
from genaipocs_mcp.adapter import anonymous, fixed_identity
from genaipocs_mcp.auth import DevTokenIssuer, gateway_auth, jwt_auth, token_identity
from genaipocs_mcp.gateway import (
    BackendConnector,
    DevTokenExchanger,
    TokenExchanger,
    create_gateway,
)
from genaipocs_mcp.servers import create_server

DEFAULT_PORTS = {
    "gateway": 8100,
    "catalog": 8101,
    "ticketing": 8102,
    "refunds": 8103,
    "partner-sim": 8110,
}


def _exchanger(settings: Settings) -> TokenExchanger:
    if settings.mcp.exchanger == "gcp":
        from genaipocs_mcp.gcp import GcpTokenExchanger

        return GcpTokenExchanger.from_settings(settings.mcp, settings.gcp)
    if settings.mcp.exchanger == "entra":
        from genaipocs_mcp.entra import EntraOboExchanger

        return EntraOboExchanger.from_settings(settings.mcp.entra)
    if settings.mcp.exchanger == "aws":
        from genaipocs_mcp.aws import StsTokenExchanger

        return StsTokenExchanger.from_settings(settings.mcp, settings.sts)
    if settings.environment != "local":
        raise SystemExit("El STS de desarrollo solo existe en local: MCP__EXCHANGER=aws|entra|gcp.")
    issuer = DevTokenIssuer.load_or_create(
        Path(settings.mcp.dev_private_key_file), issuer=settings.mcp.issuer
    )
    return DevTokenExchanger(issuer)


def _connector(settings: Settings) -> BackendConnector:
    if settings.mcp.exchanger == "gcp":
        # Servidores en Cloud Run privados con IAM (15.4): además del JWT, un ID token de Google.
        from genaipocs_mcp.gcp import gcp_connector

        return gcp_connector(settings.mcp, settings.gcp)
    return lambda name, token: Client(settings.mcp.servers[name], auth=token)


def _gateway(settings: Settings, public_url: str) -> FastMCP[Any]:
    if settings.mcp.auth != "jwt":
        raise SystemExit("El gateway exige MCP__AUTH=jwt.")
    return create_gateway(
        list(settings.mcp.servers),
        settings=settings.mcp,
        connect=_connector(settings),
        exchanger=_exchanger(settings),
        auth=gateway_auth(settings.mcp, public_url=public_url),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Servidores MCP de Genaipocs")
    parser.add_argument("server", choices=sorted(DEFAULT_PORTS))
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    settings = get_settings()
    # FastMCP 4 traza de serie con el proveedor global de OTel (`tools/call {tool}`) y lee el
    # contexto de la traza de `_meta` del mensaje MCP.
    setup_observability(settings, service_name=f"mcp_{args.server}")
    port = args.port or DEFAULT_PORTS[args.server]
    host = args.host or settings.mcp.host
    public_url = settings.mcp.public_url_template.format(port=port)
    if args.server == "partner-sim":
        import uvicorn

        from genaipocs_mcp.partner_sim import create_partner_app

        if settings.environment != "local":
            raise SystemExit("El partner simulado solo existe en local.")
        partner = settings.mcp.partner
        app = create_partner_app(
            client_id=partner.client_id,
            client_secret=partner.client_secret.get_secret_value(),
            redirect_uris=[partner.redirect_url],
        )
        uvicorn.run(app, host=host, port=port, log_level="info")
        return
    if args.server == "gateway":
        _gateway(settings, public_url).run(
            transport="http", host=host, port=port, show_banner=False
        )
        return

    personal_data = args.server != "catalog"
    if settings.mcp.auth == "jwt":
        auth = jwt_auth(settings.mcp, args.server, public_url=public_url)
        mcp = settings.mcp
        by_token = token_identity(mcp.customer_claim, mcp.identity_links)
        identity = by_token if personal_data else anonymous
    elif settings.environment == "local":
        auth = None
        identity = fixed_identity(settings.mcp.dev_customer_id) if personal_data else anonymous
    else:
        raise SystemExit("Fuera de local los servidores MCP exigen MCP__AUTH=jwt.")

    ticketing = HttpTicketingClient.from_settings(settings.ticketing_api)

    @asynccontextmanager
    async def lifespan(_: FastMCP[Any]) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await ticketing.aclose()

    server = create_server(args.server, ticketing, identity=identity, auth=auth, lifespan=lifespan)
    server.run(transport="http", host=host, port=port, show_banner=False)


if __name__ == "__main__":
    main()
