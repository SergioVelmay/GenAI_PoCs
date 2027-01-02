"""Configuración del edge (`EDGE__*`). Por defecto, local y sin coste."""

from typing import Literal, Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from genaipocs_core.config import ENTRA_USER_CLAIM
from genaipocs_core.ports.retrieval import RetrievalStrategy


class EdgeSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="EDGE__",
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )
    # Peticiones en curso por réplica. Por encima de su parte (dominio), cada plan recibe 503.
    capacity: int = Field(default=64, ge=1)
    # Tiempo máximo de una petición: acota reintentos, esperas de cuota y la llamada al modelo.
    request_budget_seconds: float = Field(default=20.0, gt=0)
    overloaded_retry_after_seconds: float = Field(default=1.0, gt=0)
    # jwt: bearer opcional (sin token = anónimo por IP). none: todos anónimos (solo pruebas).
    auth: Literal["jwt", "none"] = "jwt"
    issuer: str = "https://auth.genaipocs.local"
    audience: str = "api://genaipocs-edge"
    plan_claim: str = "plan"
    # Claim con el cliente de Genaipocs, dueño de los casos. En la nube, uno que solo escriba el
    # administrador (Cognito: `custom:customer_id`); el `sub` de Cognito o Entra ID no lo es.
    customer_claim: str = Field(default="sub", min_length=1)
    # Usuario del IdP -> cliente, con la misma semántica que MCP__IDENTITY_LINKS: con Entra ID, el
    # claim es el `oid` y quien no esté aquí no tiene cliente. Vacío = el claim ya es el cliente.
    identity_links: dict[str, str] = {}
    # Nube: JWKS de Entra ID / Cognito. Local: clave pública o la del emisor de desarrollo.
    jwks_uri: str = ""
    public_key_file: str = ""
    dev_private_key_file: str = ".secrets/mcp-dev-key.pem"
    # extractive: citas literales sin modelo (coste 0). llm-extractive: el modelo elige citas
    # (coste). generative: el modelo redacta en streaming con citas verificadas al final (coste).
    answer_mode: Literal["extractive", "llm-extractive", "generative"] = "extractive"
    # Estrategia de búsqueda del asistente. hybrid (BM25 + vector) por defecto; con un almacén
    # que solo hace vector (Firestore Standard, 15.4), vector: si no, cada pregunta da 503.
    retrieval_strategy: RetrievalStrategy = "hybrid"
    # Plan B (10.7): con el modelo saturado, responder con citas literales en vez de un 503.
    degrade_on_saturation: bool = True
    # Cada cuánto se manda un comentario SSE si no hay datos (proxies que cortan conexiones
    # inactivas, típicamente a los 60 s).
    heartbeat_seconds: float = Field(default=15.0, gt=0)
    # Casos (fase 10.5). postgres: altas idempotentes y estado compartidos con los workers
    # (conecta al primer uso). memory: solo pruebas. disabled: /cases responde 503.
    cases_backend: Literal["postgres", "memory", "disabled"] = "postgres"
    cases_topic: str = "support.emails"
    # Bulkhead propio de /cases (fase 10.7): un alta es barata (una transacción) y no debe
    # quedarse sin hueco porque las preguntas al modelo ocupen toda la capacidad.
    cases_capacity: int = Field(default=32, ge=1)
    case_poll_seconds: float = Field(default=1.0, gt=0)
    # Tiempo máximo de un stream de seguimiento; después, `event: timeout` y el cliente reconecta.
    case_stream_seconds: float = Field(default=300.0, gt=0)
    # Evaluación online (fase 11.6): fracción de respuestas calculadas que puntúa un LLM-juez
    # (coste: una llamada al modelo juez por muestra). 0 = desactivada.
    online_eval_rate: float = Field(default=0.0, ge=0, le=1)
    online_eval_per_minute: int = Field(default=10, ge=1)

    @model_validator(mode="after")
    def _oid_needs_identity_links(self) -> Self:
        # Como en el gateway MCP: el `oid` de Entra nunca es un `customer_id`.
        if self.customer_claim == ENTRA_USER_CLAIM and not self.identity_links:
            raise ValueError(
                f"EDGE__CUSTOMER_CLAIM={ENTRA_USER_CLAIM} necesita EDGE__IDENTITY_LINKS con el "
                'cliente de cada usuario (\'{"<oid>": "cus_1"}\').'
            )
        return self
