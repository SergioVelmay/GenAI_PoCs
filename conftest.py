from __future__ import annotations

import asyncio
import configparser
import ssl
import sys
import urllib.request
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import boto3
import pytest
from botocore.config import Config


@pytest.fixture(autouse=True)
def _no_remote_configuration(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Fase 14 A.11: con APP_CONFIG__ENDPOINT en el shell, `Settings()` leería App Configuration
    (red y nube). Los tests nunca: sin la variable y con la caché vacía en cada test."""
    from genaipocs_core.config import set_configuration_source

    monkeypatch.delenv("APP_CONFIG__ENDPOINT", raising=False)
    monkeypatch.delenv("APP_CONFIG__LABEL", raising=False)
    set_configuration_source(None)
    yield
    set_configuration_source(None)


def pytest_asyncio_loop_factories(
    config: pytest.Config, item: pytest.Item
) -> Mapping[str, Callable[[], asyncio.AbstractEventLoop]]:
    # psycopg 3 asíncrono (checkpointer de LangGraph) no funciona con el bucle Proactor de Windows.
    if sys.platform == "win32" and item.get_closest_marker("integration"):
        return {"selector": asyncio.SelectorEventLoop}
    return {"default": asyncio.new_event_loop}


# AWS Emulator oficial (checkpoint G→13.2; aquí desde la 9.P1 para que lo usen todos los árboles
# de tests): `docker compose --profile aws up -d`. En cada arranque
# genera un certificado y unas claves SigV4 que escribe en `.aws-emulator/9297/` (montado desde el
# contenedor). Los clientes se construyen con esos ficheros de forma explícita: no dependen de
# `AWS_*` del shell, y unas credenciales reales nunca llegan a usarse en estos tests.
AWS_EMULATOR_URL = "https://127.0.0.1:9297"
AWS_EMULATOR_DIR = Path(__file__).resolve().parent / ".aws-emulator" / "9297"
# Una región cualquiera: el emulador es de una región y una cuenta (000000000000).
AWS_EMULATOR_REGION = "eu-west-1"


def _aws_emulator_healthy(ca_file: Path) -> bool:
    context = ssl.create_default_context(cafile=str(ca_file))
    try:
        with urllib.request.urlopen(
            f"{AWS_EMULATOR_URL}/__admin/health", context=context, timeout=2
        ) as response:
            return bool(response.status == 200)
    except OSError:
        return False


@pytest.fixture(scope="session")
def aws_emulator() -> Callable[[str], Any]:
    """Factoría `servicio -> cliente boto3` contra el emulador; salta si no está arrancado."""
    ca_file = AWS_EMULATOR_DIR / "ca.pem"
    credentials_file = AWS_EMULATOR_DIR / "emulator_credentials"
    if not (ca_file.exists() and credentials_file.exists() and _aws_emulator_healthy(ca_file)):
        pytest.skip(f"AWS Emulator no está arrancado en {AWS_EMULATOR_URL}")
    credentials = configparser.ConfigParser()
    credentials.read(credentials_file)
    session = boto3.Session(
        aws_access_key_id=credentials["default"]["aws_access_key_id"],
        aws_secret_access_key=credentials["default"]["aws_secret_access_key"],
        region_name=AWS_EMULATOR_REGION,
    )
    # Un solo endpoint por IP para todos los servicios: sin prefijos de host (`data-`, `sync-`)
    # y S3 en path style (el emulador rechaza el bucket en el nombre de host).
    config = Config(inject_host_prefix=False, s3={"addressing_style": "path"})

    def client(service: str) -> Any:
        return session.client(
            service,  # type: ignore[call-overload]
            endpoint_url=AWS_EMULATOR_URL,
            verify=str(ca_file),
            config=config,
        )

    return client
