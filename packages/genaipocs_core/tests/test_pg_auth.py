"""PostgreSQL sin contraseña (4.P2): configuración, TLS y token de cada nube, sin red."""

from __future__ import annotations

import ssl
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import certifi
import pytest
from pydantic import ValidationError

from genaipocs_core.adapters.postgres import auth, database
from genaipocs_core.config import PostgresSettings


def settings(**values: Any) -> PostgresSettings:
    return PostgresSettings(**values)


def test_defaults_keep_local_password_and_libpq_tls() -> None:
    local = settings(password="genaipocslocal")
    assert (local.auth, local.ssl, local.vector_index) == ("password", "prefer", "hnsw")
    assert auth.connect_args(local) == {}


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"auth": "azure", "password": "x", "ssl": "require"}, "PASSWORD va vacía"),
        ({"auth": "aws"}, "require|verify-full"),
        ({"ssl": "require", "ssl_root_cert": "ca.pem"}, "SSL_ROOT_CERT"),
    ],
)
def test_token_auth_needs_tls_and_no_static_password(values: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        settings(**values)


def test_tls_arguments() -> None:
    assert auth.connect_args(settings(ssl="require")) == {"ssl": "require"}
    assert auth.connect_args(settings(ssl="verify-full")) == {"ssl": "verify-full"}
    context = auth.ssl_argument(settings(ssl="verify-full", ssl_root_cert=certifi.where()))
    assert isinstance(context, ssl.SSLContext) and context.check_hostname


async def test_aws_token_is_signed_for_the_host_user_and_region(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}

    class FakeClient:
        def generate_db_auth_token(self, **kwargs: Any) -> str:
            calls["token"] = kwargs
            return "aurora-token"

    class FakeSession:
        def __init__(self, **kwargs: Any) -> None:
            calls["session"] = kwargs

        def client(self, service: str) -> FakeClient:
            calls["service"] = service
            return FakeClient()

    monkeypatch.setattr("boto3.Session", FakeSession)
    config = settings(
        auth="aws",
        ssl="require",
        host="genaipocs.cluster-x.eu-west-1.rds.amazonaws.com",
        user="retrieval",
        aws_region="eu-west-1",
    )

    args = auth.connect_args(config)

    assert args["ssl"] == "require" and await args["password"]() == "aurora-token"
    assert calls["session"] == {"profile_name": None, "region_name": "eu-west-1"}
    assert calls["service"] == "rds"
    assert calls["token"] == {
        "DBHostname": "genaipocs.cluster-x.eu-west-1.rds.amazonaws.com",
        "Port": 5432,
        "DBUsername": "retrieval",
        "Region": "eu-west-1",
    }


async def test_azure_token_uses_the_postgres_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    scopes: list[str] = []

    class FakeCredential:
        def get_token(self, scope: str) -> SimpleNamespace:
            scopes.append(scope)
            return SimpleNamespace(token="entra-token")

    monkeypatch.setattr("azure.identity.DefaultAzureCredential", FakeCredential)
    provider = auth.password_provider(settings(auth="azure", ssl="require"))

    assert provider is not None and await provider() == "entra-token"
    assert scopes == ["https://ossrdbms-aad.database.windows.net/.default"]


async def test_gcp_token_refreshes_only_when_expired(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeCredentials:
        def __init__(self) -> None:
            self.token: str | None = None
            self.expiry: datetime | None = None
            self.refreshes = 0

        @property
        def valid(self) -> bool:
            return self.expiry is not None and self.expiry > datetime.now(UTC)

        def refresh(self, _: object) -> None:
            self.refreshes += 1
            self.token = f"alloydb-token-{self.refreshes}"
            self.expiry = datetime.now(UTC) + timedelta(hours=1)

    credentials = FakeCredentials()
    requested: list[list[str]] = []

    def fake_default(scopes: list[str]) -> tuple[FakeCredentials, str]:
        requested.append(scopes)
        return credentials, "genaipocs"

    monkeypatch.setattr("google.auth.default", fake_default)
    provider = auth.password_provider(settings(auth="gcp", ssl="require"))

    assert provider is not None
    assert [await provider(), await provider()] == ["alloydb-token-1"] * 2
    assert credentials.refreshes == 1
    assert requested == [["https://www.googleapis.com/auth/alloydb.login"]]


def test_create_engine_passes_token_and_tls_to_asyncpg(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def fake_engine(url: str, **kwargs: Any) -> str:
        captured.update(url=url, **kwargs)
        return "engine"

    monkeypatch.setattr(database, "create_async_engine", fake_engine)
    monkeypatch.setattr(auth, "_aws", lambda _: lambda: "aurora-token", raising=True)
    database.create_engine(settings(auth="aws", ssl="require", user="retrieval"))

    connect = captured["connect_args"]
    assert connect["ssl"] == "require" and callable(connect["password"])
    assert connect["server_settings"]["application_name"] == "genaipocs"
    assert ":@" in captured["url"]  # Sin contraseña en la URL: la pone el token.
