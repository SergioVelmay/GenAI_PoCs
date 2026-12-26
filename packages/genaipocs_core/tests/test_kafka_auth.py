"""Kafka sin claves (3.P7): el token OAUTHBEARER de cada nube, sin red ni credenciales.

Las librerías de identidad se sustituyen por dobles; lo que se prueba es lo nuestro: el ámbito de
Event Hubs, el formato del token de Google y que la caducidad llega en segundos.
"""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from genaipocs_core.adapters import kafka_auth
from genaipocs_core.adapters.kafka_auth import event_hubs_scope, gcp_kafka_token, oauth_callback
from genaipocs_core.config import KafkaSettings


def _settings(provider: str, **extra: Any) -> KafkaSettings:
    return KafkaSettings.model_validate(
        {
            "security_protocol": "SASL_SSL",
            "sasl_mechanism": "OAUTHBEARER",
            "oauth_provider": provider,
            **extra,
        }
    )


def _segment(text: str) -> Any:
    return json.loads(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)))


def test_the_event_hubs_scope_is_the_namespace_host() -> None:
    scope = event_hubs_scope("ehns-genaipocs-dev-swc-001.servicebus.windows.net:9093")

    assert scope == "https://ehns-genaipocs-dev-swc-001.servicebus.windows.net/.default"


def test_the_gcp_token_wraps_the_access_token_like_googles_local_server() -> None:
    expiry = datetime(2026, 12, 7, 13, 0, tzinfo=UTC)

    token = gcp_kafka_token("ya29.secreto", "app@genaipocs.iam.gserviceaccount.com", expiry)

    header, payload, access = token.split(".")
    assert _segment(header) == {"typ": "JWT", "alg": "GOOG_OAUTH2_TOKEN"}
    claims = _segment(payload)
    assert claims["iss"] == "Google" and claims["sub"] == "app@genaipocs.iam.gserviceaccount.com"
    assert claims["exp"] == expiry.timestamp()
    assert base64.urlsafe_b64decode(access + "=" * (-len(access) % 4)) == b"ya29.secreto"
    assert "=" not in token  # Sin relleno, como base64url de un JWT.


def test_azure_asks_entra_id_for_the_namespace_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    scopes: list[str] = []

    class FakeCredential:
        def get_token(self, scope: str) -> Any:
            scopes.append(scope)
            return SimpleNamespace(token="eyJ.entra", expires_on=1_765_112_400)

    monkeypatch.setattr("azure.identity.DefaultAzureCredential", FakeCredential)
    callback = oauth_callback(
        _settings("azure", bootstrap_servers="ehns-x.servicebus.windows.net:9093")
    )

    assert callback("") == ("eyJ.entra", 1_765_112_400.0)
    assert scopes == ["https://ehns-x.servicebus.windows.net/.default"]


def test_aws_signs_with_the_official_signer_and_returns_seconds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, ...]] = []

    def generate(region: str) -> tuple[str, int]:
        calls.append((region,))
        return "aHR0cHM6Ly9rYWZrYQ", 1_765_112_400_000

    def from_profile(region: str, profile: str) -> tuple[str, int]:
        calls.append((region, profile))
        return "cHJvZmlsZQ", 1_765_112_400_000

    from aws_msk_iam_sasl_signer import MSKAuthTokenProvider

    monkeypatch.setattr(MSKAuthTokenProvider, "generate_auth_token", generate)
    monkeypatch.setattr(MSKAuthTokenProvider, "generate_auth_token_from_profile", from_profile)

    assert oauth_callback(_settings("aws"))("") == ("aHR0cHM6Ly9rYWZrYQ", 1_765_112_400.0)
    assert oauth_callback(_settings("aws", aws_profile="genaipocs"))("")[0] == "cHJvZmlsZQ"
    assert calls == [("eu-north-1",), ("eu-north-1", "genaipocs")]


class FakeGoogleCredentials:
    def __init__(self, email: str | None) -> None:
        self.valid = False
        self.token: str | None = None
        self.expiry: datetime | None = None
        if email:
            self.service_account_email = email

    def refresh(self, request: object) -> None:
        self.valid, self.token = True, "ya29.refrescado"
        self.expiry = datetime(2026, 12, 7, 13, 0)  # google-auth la da sin zona (UTC).


def test_gcp_refreshes_and_uses_the_service_account(monkeypatch: pytest.MonkeyPatch) -> None:
    credentials = FakeGoogleCredentials("app@genaipocs.iam.gserviceaccount.com")
    monkeypatch.setattr("google.auth.default", lambda scopes: (credentials, "genaipocs"))

    token, expires = oauth_callback(_settings("gcp"))("")

    assert _segment(token.split(".")[1])["sub"] == "app@genaipocs.iam.gserviceaccount.com"
    assert expires == datetime(2026, 12, 7, 13, 0, tzinfo=UTC).timestamp()


def test_gcp_with_user_credentials_needs_the_principal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("google.auth.default", lambda scopes: (FakeGoogleCredentials(None), "p"))

    with pytest.raises(ValueError, match="GCP_PRINCIPAL"):
        oauth_callback(_settings("gcp"))("")

    token, _ = oauth_callback(_settings("gcp", gcp_principal="sergio@genaipocs.example"))("")
    assert _segment(token.split(".")[1])["sub"] == "sergio@genaipocs.example"


def test_the_token_is_valid_for_now_and_not_before(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime.now(UTC)
    token = gcp_kafka_token("t", "p", now + timedelta(hours=1))

    claims = _segment(token.split(".")[1])
    assert claims["iat"] <= claims["exp"]
    assert kafka_auth._b64("ñ") == base64.urlsafe_b64encode("ñ".encode()).decode().rstrip("=")
