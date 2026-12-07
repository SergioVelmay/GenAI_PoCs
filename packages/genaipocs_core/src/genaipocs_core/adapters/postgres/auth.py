"""PostgreSQL gestionado sin contraseña (pasada 4.P2): el token de la nube como contraseña.

asyncpg acepta como `password` una función (también asíncrona) a la que llama **en cada conexión
nueva**: el pool de SQLAlchemy nunca guarda un token caducado. Cada nube saca el token de la
identidad del proceso (Managed Identity, rol de IAM, cuenta de servicio o tu sesión de CLI):

- Azure, Flexible Server: token de Entra ID para `ossrdbms-aad.database.windows.net` (~1 h);
  `POSTGRES__USER` = el nombre del principal dado de alta como administrador o rol de Entra.
- AWS, Aurora/RDS: token IAM firmado en local con SigV4 (`generate_db_auth_token`, 15 min, sin
  llamada de red); permiso `rds-db:connect` y un usuario con `GRANT rds_iam`.
- GCP, AlloyDB: token de acceso OAuth 2.0 (ámbito `alloydb.login`); `POSTGRES__USER` = el correo
  (en una cuenta de servicio, sin `.gserviceaccount.com`), flag `alloydb.iam_authentication`.

El token viaja como contraseña: la configuración exige TLS (`POSTGRES__SSL`). Las librerías de
cada nube se importan al construir el proveedor: no obligan a instalar las de las otras.
"""

from __future__ import annotations

import asyncio
import ssl as ssl_module
import threading
from collections.abc import Awaitable, Callable
from typing import Any

from genaipocs_core.config import PostgresSettings

type PasswordProvider = Callable[[], Awaitable[str]]

AZURE_SCOPE = "https://ossrdbms-aad.database.windows.net/.default"
ALLOYDB_SCOPE = "https://www.googleapis.com/auth/alloydb.login"


def password_provider(settings: PostgresSettings) -> PasswordProvider | None:
    match settings.auth:
        case "password":
            return None
        case "azure":
            token = _azure()
        case "aws":
            token = _aws(settings)
        case "gcp":
            token = _gcp()

    async def provide() -> str:
        # Los SDK de identidad son síncronos (y pueden ir a la red): fuera del bucle de eventos.
        return await asyncio.to_thread(token)

    return provide


def ssl_argument(settings: PostgresSettings) -> str | ssl_module.SSLContext:
    if settings.ssl == "verify-full" and settings.ssl_root_cert:
        context = ssl_module.create_default_context(cafile=settings.ssl_root_cert)
        context.check_hostname = True
        return context
    return settings.ssl


def connect_args(settings: PostgresSettings) -> dict[str, Any]:
    """Argumentos de `asyncpg.connect`: TLS y, con token, la contraseña como función."""
    args: dict[str, Any] = {}
    if settings.ssl != "prefer":
        args["ssl"] = ssl_argument(settings)
    provider = password_provider(settings)
    if provider is not None:
        args["password"] = provider
    return args


def _azure() -> Callable[[], str]:
    from azure.identity import DefaultAzureCredential

    # La credencial cachea el token y lo renueva antes de caducar.
    credential = DefaultAzureCredential()

    def token() -> str:
        return credential.get_token(AZURE_SCOPE).token

    return token


def _aws(settings: PostgresSettings) -> Callable[[], str]:
    import boto3

    session = boto3.Session(
        profile_name=settings.aws_profile or None, region_name=settings.aws_region
    )
    client = session.client("rds")

    def token() -> str:
        return str(
            client.generate_db_auth_token(
                DBHostname=settings.host,
                Port=settings.port,
                DBUsername=settings.user,
                Region=settings.aws_region,
            )
        )

    return token


def _gcp() -> Callable[[], str]:
    import google.auth
    from google.auth.transport.requests import Request

    credentials, _ = google.auth.default(scopes=[ALLOYDB_SCOPE])
    lock = threading.Lock()

    def token() -> str:
        with lock:  # Dos conexiones a la vez no refrescan dos veces.
            if not credentials.valid:
                credentials.refresh(Request())  # type: ignore[no-untyped-call]
            return str(credentials.token)

    return token
