"""Identidad gestionada emulada para un contenedor local, con la sesión de `az` (14 A.8).

En Azure, el collector (`infra/otel/collector-azure.yaml`) escribe en Application Insights con su
identidad gestionada: la extensión `azureauth` pide el token al endpoint de identidad del
servicio. En local no hay identidad gestionada y Application Insights no admite claves
(`local_authentication_enabled = false`). Este script hace de endpoint de identidad con el
protocolo de App Service (`IDENTITY_ENDPOINT` + `IDENTITY_HEADER`, el que prueba primero el SDK de
Go) y entrega tokens de **tu** sesión de `az`, sin service principal ni secretos en el repo.

Límites (es una herramienta de desarrollo):
- solo escucha en 127.0.0.1 y solo responde con la cabecera secreta (`LOCAL_IDENTITY_SECRET`);
- solo da tokens para las audiencias permitidas (por defecto, la ingesta de Azure Monitor), nunca
  para ARM ni para otros servicios;
- el contenedor actúa con tus permisos sobre esa audiencia (aquí, Monitoring Metrics Publisher).

    export LOCAL_IDENTITY_SECRET=$(python -c "import secrets; print(secrets.token_hex(16))")
    AZURE_CONFIG_DIR=... uv run python scripts/local_identity_endpoint.py --port 8181
    # en el contenedor: IDENTITY_ENDPOINT=http://host.docker.internal:8181/msi/token
    #                   IDENTITY_HEADER=$LOCAL_IDENTITY_SECRET
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import sys
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

MONITOR_INGESTION = "https://monitor.azure.com"
TOKEN_PATH = "/msi/token"

# (audiencia) -> (token, expira en segundos epoch)
TokenProvider = Callable[[str], tuple[str, int]]


def _audience(resource: str) -> str:
    return resource.removesuffix("/.default").rstrip("/")


def token_response(
    url: str,
    headers: dict[str, str],
    *,
    secret: str,
    allowed: frozenset[str],
    get_token: TokenProvider,
) -> tuple[int, dict[str, str]]:
    """Respuesta del endpoint de App Service (`api-version=2019-08-01`): estado y JSON."""
    parsed = urlparse(url)
    if parsed.path != TOKEN_PATH:
        return 404, {"error": "not_found"}
    sent = headers.get("x-identity-header", "")
    if not secret or not hmac.compare_digest(sent.encode(), secret.encode()):
        return 401, {"error": "invalid_identity_header"}
    resource = parse_qs(parsed.query).get("resource", [""])[0]
    if _audience(resource) not in allowed:
        return 403, {"error": "audience_not_allowed", "resource": resource}
    token, expires_on = get_token(_audience(resource))
    return 200, {
        "access_token": token,
        "expires_on": str(expires_on),
        "resource": resource,
        "token_type": "Bearer",
    }


def az_cli_token_provider() -> TokenProvider:
    from azure.identity import AzureCliCredential

    credential = AzureCliCredential()

    def get(audience: str) -> tuple[str, int]:
        access = credential.get_token(f"{audience}/.default")
        return access.token, access.expires_on

    return get


def serve(port: int, secret: str, allowed: frozenset[str], get_token: TokenProvider) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            lowered = {k.lower(): v for k, v in self.headers.items()}
            status, body = token_response(
                self.path, lowered, secret=secret, allowed=allowed, get_token=get_token
            )
            payload = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            # Sin la query ni las cabeceras: solo método, ruta y estado.
            sys.stderr.write(f"{self.command} {urlparse(self.path).path} {args[1]}\n")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Endpoint de identidad en http://127.0.0.1:{port}{TOKEN_PATH} ({', '.join(allowed)})")
    server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8181)
    parser.add_argument("--allow", action="append", default=[], help="Audiencia extra permitida")
    args = parser.parse_args()
    secret = os.environ.get("LOCAL_IDENTITY_SECRET", "")
    if len(secret) < 16:
        parser.error("LOCAL_IDENTITY_SECRET (16 caracteres o más) es obligatoria.")
    allowed = frozenset({MONITOR_INGESTION, *(_audience(a) for a in args.allow)})
    serve(args.port, secret, allowed, az_cli_token_provider())


if __name__ == "__main__":
    main()
