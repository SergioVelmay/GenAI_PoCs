"""Configuración de los workers del flujo asíncrono (variables `ORCHESTRATOR__*`)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class OrchestratorSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ORCHESTRATOR__",
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        # Un error de arranque va a los logs y no debe mostrar valores (hay un secreto).
        hide_input_in_errors=True,
    )

    # rabbitmq en local; sqs (ElasticMQ/AWS), servicebus (emulador/Azure) y pubsub
    # (emulador/GCP, 9.G3) para la nube.
    broker: Literal["rabbitmq", "sqs", "servicebus", "pubsub"] = "rabbitmq"
    # inprocess: el worker ejecuta el especialista. a2a: lo llama en su contenedor (A2A__URLS).
    specialists: Literal["inprocess", "a2a"] = "inprocess"
    # RabbitMQ: forman parte de la declaración de la cola (productor y workers deben coincidir).
    max_deliveries: int = 5
    retry_delay_ms: int = 1_000
    # Casos en paralelo por proceso: cada uno es una o varias llamadas al LLM.
    prefetch: int = 4
    # Relay del outbox (fase 10.5): eventos por lote y espera cuando no hay nada pendiente
    # (latencia añadida en el peor caso).
    relay_batch_size: int = 100
    relay_idle_seconds: float = 0.5
    # Juez online de los especialistas (fase 12.3): fracción de turnos evaluados y tope por
    # minuto. Cada muestra es una llamada al juez (coste): apagado por defecto.
    online_eval_rate: float = Field(default=0.0, ge=0, le=1)
    online_eval_per_minute: int = Field(default=10, ge=1)
    # Consola de operaciones (9.P4): devolver la decisión a la espera con SLA de cada nube.
    # AWS: SendTaskSuccess con las credenciales del entorno (rol con la política case-reviewer);
    # el endpoint, solo para el AWS Emulator.
    review_aws_region: str = "eu-north-1"
    review_aws_endpoint_url: str | None = None
    # Azure: output case_review.decide_url de Terraform ({case_id} se sustituye) y la clave de
    # función (secreto: en local, en .env; en la nube, Key Vault o Entra ID en la fase 14).
    review_azure_decide_url: str = ""
    review_azure_function_key: SecretStr | None = None
    # 14 B.7: con Entra ID delante de decide, el token en lugar de la clave (output
    # case_review_app_id_uri de azure-identity + "/.default"). Vacío: la clave.
    review_azure_token_scope: str = ""
    review_timeout_s: float = Field(default=10.0, gt=0)
