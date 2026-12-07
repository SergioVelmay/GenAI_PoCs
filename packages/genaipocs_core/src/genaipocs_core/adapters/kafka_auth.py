"""Kafka sin claves (3.P7): el token OAUTHBEARER de cada nube para `confluent-kafka`.

librdkafka pide el token llamando a `oauth_cb(config) -> (token, caduca_en_epoch_s)` cuando lo
necesita (al conectar y antes de que caduque). Cada nube lo saca de la identidad del proceso:

- Azure, Event Hubs (:9093): token de Entra ID para `https://<namespace>/.default`; roles
  Azure Event Hubs Data Sender y Data Receiver.
- AWS, MSK con IAM (:9098): URL prefirmada con SigV4 (`kafka-cluster:Connect`) en base64, con el
  firmador oficial; política `kafka-cluster:*` sobre el clúster, los temas y el grupo.
- GCP, Managed Kafka (:9092): `cabecera.carga.access_token` en base64url (formato propio de
  Google, no un JWT firmado); `roles/managedkafka.client`.

Las tres librerías se importan al pedir el token: el adaptador no obliga a instalar las de las
otras nubes.
"""

from __future__ import annotations

import base64
import json
import time
from collections.abc import Callable
from datetime import UTC, datetime

from genaipocs_core.config import KafkaSettings

type OAuthCallback = Callable[[str], tuple[str, float]]

# Formato de Google Managed Kafka (googleapis/managedkafka, kafka_gcp_credentials_server.py).
_GCP_HEADER = json.dumps({"typ": "JWT", "alg": "GOOG_OAUTH2_TOKEN"})
_GCP_SCOPE = "https://www.googleapis.com/auth/cloud-platform"


def oauth_callback(settings: KafkaSettings) -> OAuthCallback:
    match settings.oauth_provider:
        case "azure":
            return _azure(settings)
        case "aws":
            return _aws(settings)
        case "gcp":
            return _gcp(settings)
        case _:
            raise ValueError("OAUTHBEARER necesita KAFKA__OAUTH_PROVIDER=azure|aws|gcp.")


def event_hubs_scope(bootstrap_servers: str) -> str:
    """`ehns-x.servicebus.windows.net:9093` → `https://ehns-x.servicebus.windows.net/.default`."""
    host = bootstrap_servers.split(",")[0].strip().rsplit(":", 1)[0]
    return f"https://{host}/.default"


def _azure(settings: KafkaSettings) -> OAuthCallback:
    from azure.identity import DefaultAzureCredential

    credential = DefaultAzureCredential()
    scope = event_hubs_scope(settings.bootstrap_servers)

    def token(_: str) -> tuple[str, float]:
        access = credential.get_token(scope)
        return access.token, float(access.expires_on)

    return token


def _aws(settings: KafkaSettings) -> OAuthCallback:
    from aws_msk_iam_sasl_signer import MSKAuthTokenProvider

    def token(_: str) -> tuple[str, float]:
        if settings.aws_profile:
            signed, expiry_ms = MSKAuthTokenProvider.generate_auth_token_from_profile(
                settings.aws_region, settings.aws_profile
            )
        else:
            signed, expiry_ms = MSKAuthTokenProvider.generate_auth_token(settings.aws_region)
        return str(signed), int(expiry_ms) / 1000

    return token


def gcp_kafka_token(access_token: str, principal: str, expiry: datetime) -> str:
    """El token que espera Managed Kafka: tres segmentos base64url sin relleno, como un JWT."""
    payload = json.dumps(
        {
            "exp": expiry.replace(tzinfo=UTC).timestamp(),
            "iss": "Google",
            "iat": time.time(),
            "sub": principal,
        }
    )
    return ".".join(_b64(part) for part in (_GCP_HEADER, payload, access_token))


def _gcp(settings: KafkaSettings) -> OAuthCallback:
    import google.auth
    from google.auth.transport.requests import Request

    credentials, _ = google.auth.default(scopes=[_GCP_SCOPE])

    def token(_: str) -> tuple[str, float]:
        if not credentials.valid:
            credentials.refresh(Request())  # type: ignore[no-untyped-call]
        principal = settings.gcp_principal or getattr(credentials, "service_account_email", "")
        if not principal:
            raise ValueError("Con ADC de usuario, KAFKA__GCP_PRINCIPAL debe ser tu correo.")
        expiry = credentials.expiry
        if not isinstance(expiry, datetime):
            raise ValueError("Las credenciales de Google no tienen caducidad tras refrescarlas.")
        return (
            gcp_kafka_token(str(credentials.token), principal, expiry),
            expiry.replace(tzinfo=UTC).timestamp(),
        )

    return token


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")
