"""Configuración tipada por entorno. Lee variables de entorno y `.env` (p. ej. BEDROCK__REGION)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from decimal import Decimal
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal, Self
from urllib.parse import quote, urlsplit

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic.fields import FieldInfo
from pydantic_settings import (
    BaseSettings,
    NoDecode,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from genaipocs_core.ports.configuration import KEY_SEPARATOR, ConfigurationSource

if TYPE_CHECKING:
    from genaipocs_core.application.llm.pricing import ExchangeRate, PriceTable


class LLMProvider(StrEnum):
    AZURE = "azure"
    AWS = "aws"
    # Pasada GCP: Gemini desde la 2.G1. Lo que aún no tiene adaptador (juez, embeddings...)
    # falla con un mensaje explícito en vez de caer de forma silenciosa en otro proveedor.
    GCP = "gcp"
    # Fase 10.7: proveedor simulado para pruebas de carga (latencia y cuota realistas, coste 0).
    SIMULATED = "simulated"


class SimulatedLLMSettings(BaseModel):
    """El proveedor simulado imita un despliegue real: tiempo hasta el primer token, tokens por
    segundo y una cuota TPM/RPM que devuelve 429 con `retry_after` al agotarse."""

    model: str = "gpt-4.1-mini-simulated"  # Precio de gpt-4.1-mini: coste equivalente.
    ttft_ms: int = 450
    tokens_per_second: float = 80.0
    output_tokens: int = 90
    # Cuota del "despliegue" simulado. Con RATE_LIMIT__BACKEND=redis la comparten las réplicas.
    tokens_per_minute: int = 200_000
    requests_per_minute: int = 1_200
    # Fallos 5xx aleatorios (0 = ninguno) para ver el breaker y los reintentos.
    error_rate: float = 0.0


# Razonamiento de los modelos GPT-5 de Azure (14 A.2). Vacío = modelo sin razonamiento: se envía
# `temperature`. Con valor, se envía `reasoning_effort` y no `temperature` (los de razonamiento
# solo admiten la de por defecto). `none` desactiva el razonamiento: los `gpt-5.6` solo admiten
# tools en Chat Completions con `none`. Cada modelo admite un subconjunto (`gpt-5-mini`: desde
# `minimal`).
type ReasoningEffort = Literal["", "none", "minimal", "low", "medium", "high"]


class AzureOpenAISettings(BaseModel):
    endpoint: str = ""
    # None => autenticación sin secretos con Entra ID (az login / Managed Identity).
    api_key: SecretStr | None = None
    # `v1` (14 A.2): API v1 GA de Azure OpenAI (`/openai/v1/`, sin versión fechada), la que admite
    # `reasoning_effort`. Una versión fechada (`2024-10-21`) usa el cliente `AzureOpenAI` antiguo.
    api_version: str = "v1"
    # Versión fechada para los SDK que no aceptan `v1` (azure-ai-evaluation).
    legacy_api_version: str = "2025-04-01-preview"
    reasoning_effort: ReasoningEffort = "none"
    cheap_reasoning_effort: ReasoningEffort = "none"
    judge_reasoning_effort: ReasoningEffort = "none"
    # Modelo potente (por defecto) y modelo barato para el model routing.
    # 14 A.2: los `gpt-4.1` son Deprecated (sin cuota en suscripciones nuevas; se retiran el
    # 14-04-2027). Elegidos por calidad y ciclo de vida (docs/fase-14-a-azure-creditos.md).
    chat_deployment: str = "gpt-5.6-terra"
    cheap_chat_deployment: str = "gpt-5.6-luna"
    embedding_deployment: str = "text-embedding-3-small"
    # Juez de evals: modelo distinto y más capaz que el generador (sesgo de autopreferencia).
    # Fuera del subconjunto del router (luna y terra): si no, se juzgaría a sí mismo.
    judge_deployment: str = "gpt-5.6-sol"
    # Router gestionado (2.P, `LLM_GATEWAY__ROUTER=managed`): despliegue de `model-router`, con el
    # modo (Balanced/Quality/Cost) y el subconjunto de modelos fijados en el despliegue.
    router_deployment: str = "model-router"


class BedrockSettings(BaseModel):
    region: str = "eu-north-1"
    profile: str | None = None
    chat_model_id: str = "eu.amazon.nova-2-lite-v1:0"
    cheap_chat_model_id: str = "eu.amazon.nova-lite-v1:0"
    embedding_model_id: str = "amazon.titan-embed-text-v2:0"
    judge_model_id: str = "openai.gpt-oss-120b-1:0"
    # Bedrock Rerank (p. ej. Cohere Rerank 3.5); la disponibilidad depende de la region.
    rerank_model_arn: str = ""
    # Router gestionado (2.P, `LLM_GATEWAY__ROUTER=managed`): ARN de un prompt router, p. ej. el
    # de Nova por defecto (`aws bedrock list-prompt-routers`). Solo enruta dentro de una familia
    # (Nova o Llama; no Claude) y no está en todas las regiones (no en eu-north-1).
    prompt_router_arn: str = ""


class GcpSettings(BaseModel):
    """Proyecto, región y credenciales de GCP (fase 0.G1).

    El proyecto es la unidad de aislamiento y de facturación: el equivalente de un resource
    group de Azure, pero con su propia cuota y sus APIs habilitadas una a una. Nunca hay
    claves JSON de cuenta de servicio: en local, ADC de usuario (`gcloud auth
    application-default login`); en la nube, la cuenta de servicio adjunta al recurso; en la
    CI, Workload Identity Federation.
    """

    project: str = ""
    # Región de los recursos (Pub/Sub, Cloud Storage, Vector Search, RAG Engine).
    region: str = "europe-west4"
    # Cuenta de servicio a suplantar desde local (impersonation). Vacío = la identidad de ADC.
    impersonate_service_account: str = ""


# Profundidad de razonamiento de Gemini 3+/4 (sustituye a `thinking_budget`). Vacío = el valor
# por defecto del modelo. Cada modelo admite un subconjunto: `minimal` da 400 en Gemini 4.
type ThinkingLevel = Literal["", "minimal", "low", "medium", "high"]
# Preferencia del router gestionado de Gemini (Model Optimizer, 2.P).
type RoutingPreference = Literal["PRIORITIZE_QUALITY", "BALANCED", "PRIORITIZE_COST"]


class GeminiSettings(BaseModel):
    """Modelos de Gemini (fase 2.G1). El acceso es con `google-genai`, nunca con
    `vertexai.generative_models` (retirado el 24-06-2026)."""

    # True = Gemini Enterprise Agent Platform (antes Vertex AI): el proyecto paga y manda IAM.
    # False = la Gemini Developer API con clave (solo desarrollo).
    enterprise: bool = True
    # `eu` (multirregión, ~+10 %) garantiza residencia de datos en la UE y es el valor por
    # defecto desde la S.6 (RGPD cap. V); `global` sirve todos los modelos y es el más barato.
    # Gemini 4 no se sirve en regiones sueltas como europe-west4.
    location: str = "eu"
    # Ubicación de los embeddings (15.4); vacía = `location`. Hace falta con el chat en `eu`: la
    # multirregión no sirve `gemini-embedding-001` (404 NOT_FOUND, medido el 26-12-2026). Que
    # siga en la UE (europe-west4 lo está) por la residencia de datos.
    embedding_location: str = ""
    # Solo para la Gemini Developer API (enterprise=false); con Agent Platform se deja vacío.
    api_key: SecretStr | None = None
    # Modelo potente (por defecto) y modelo barato para el model routing (verificado 14-11-2026).
    chat_model: str = "gemini-4-hydrogen"
    cheap_chat_model: str = "gemini-3.5-flash-lite"
    # Por defecto, Hydrogen piensa en `high` (salida más cara y lenta) y Flash-Lite en `minimal`
    # (puede cortar antes de tiempo un bucle de tools). `low` en los dos: se calibra en la nube.
    thinking_level: ThinkingLevel = "low"
    cheap_thinking_level: ThinkingLevel = "low"
    embedding_model: str = "gemini-embedding-001"
    # Textos por petición de embeddings (3.G2). La API admite 250 y 20 000 tokens por petición,
    # pero la referencia REST dice que `gemini-embedding-001` acepta uno solo: se confirma en la
    # nube y, si es así, se baja a 1 (las peticiones van en paralelo acotado).
    embedding_batch_size: int = Field(default=100, ge=1, le=250)
    # Juez de evals: distinto y más capaz que el generador (sesgo de autopreferencia); 5.G1.
    judge_model: str = "gemini-4-argon"
    # Razonamiento del juez, propio (no el del generador): `low` acota coste y latencia por
    # muestra; si la calibración en la nube da peor kappa que Azure, probar `medium`.
    judge_thinking_level: ThinkingLevel = "low"
    # Router gestionado (2.P, `LLM_GATEWAY__ROUTER=managed`): Model Optimizer (experimental),
    # que elige el modelo de Gemini según la preferencia. El razonamiento lo decide él.
    router_model: str = "model-optimizer-exp-04-09"
    router_preference: RoutingPreference = "BALANCED"
    # Tiempo máximo de una llamada (el SDK no reintenta: los reintentos son del gateway).
    timeout_seconds: float = 120.0
    # implicit: Gemini cachea solo los prefijos repetidos (best-effort, sin coste de escritura).
    # explicit (2.G3): `cache_checkpoint` crea un CachedContent con TTL (lectura garantizada,
    # creación a precio de entrada y almacenamiento por hora). Gemini 4 no la admite: degrada a
    # implícita.
    cache: Literal["implicit", "explicit"] = "implicit"
    # Vida de cada caché explícita: acota lo que se paga de almacenamiento si nadie la borra.
    cache_ttl_seconds: int = Field(default=600, ge=60)
    # Dónde se apunta qué caché explícita sirve a cada prefijo (10.G3). local: por réplica (cada
    # una paga la suya). redis: compartido en el Redis/Valkey de escala (`SCALE_REDIS__*`); las
    # réplicas reutilizan la misma y ninguna la borra al cerrar (caduca por su TTL).
    cache_registry: Literal["local", "redis"] = "local"


class PubSubSettings(BaseModel):
    """Pub/Sub (fase 3.G1). El emulador local se activa con `PUBSUB__EMULATOR_HOST`."""

    # Vacío = Pub/Sub real con ADC. En local, 127.0.0.1:8085 (el emulador escucha por defecto
    # en el localhost del contenedor: se arranca con --host-port=0.0.0.0:8085).
    emulator_host: str = ""
    # Vacío = el proyecto de `GCP__PROJECT`; el emulador acepta cualquiera.
    project: str = ""
    # En Pub/Sub el tema no guarda mensajes: los guarda cada suscripción. Los workers comparten
    # `<tema>.<sufijo>` (competing consumers, como una cola).
    subscription_suffix: str = "worker"
    # Solo para el emulador, donde el adaptador hace de Terraform y declara tema, suscripción y
    # dead-letter topic. En la nube los fija `infra/terraform/gcp/pubsub.tf`. Entregas: de 5 a 100.
    ack_deadline_s: int = Field(default=60, ge=10, le=600)
    max_delivery_attempts: int = Field(default=5, ge=5, le=100)
    # Exactly-once delivery en las suscripciones que declara el emulador (9.G3): sin reentregas
    # tras un `ack` correcto, pero el `ack` puede fallar. En la nube lo fija `pubsub.tf` (activo
    # en las del orquestador).
    exactly_once: bool = False
    # Latido del plazo de ack (10.G1): mientras el handler trabaja, el adaptador renueva el plazo
    # a la mitad de cada periodo, hasta este máximo (como `max_lease_duration` de la librería de
    # alto nivel). Un handler colgado deja caducar el mensaje y se reentrega. 0 = sin latido.
    max_lease_s: int = Field(default=3600, ge=0, le=86400)


class LLMGatewaySettings(BaseModel):
    # native: gateway propio (carril B). litellm: Router de LiteLLM (carril C).
    engine: Literal["native", "litellm"] = "native"
    # heuristic / llm: clasificador propio. managed (2.P): el router gestionado de cada nube
    # (`AZURE_OPENAI__ROUTER_DEPLOYMENT`, `BEDROCK__PROMPT_ROUTER_ARN`, `GEMINI__ROUTER_MODEL`).
    router: Literal["heuristic", "llm", "managed"] = "heuristic"
    # Proveedores a los que saltar, en orden, si el principal (`LLM_PROVIDER`) falla (2.G2: con
    # tres nubes, una cadena). En el entorno, separados por comas: `aws,gcp`. Vacío = sin fallback.
    fallback_providers: Annotated[tuple[LLMProvider, ...], NoDecode] = ()
    max_retries: int = 2
    # Límites en cliente por despliegue; ajústalos a la cuota real (TPM) de tu suscripción.
    requests_per_minute: int = 30
    tokens_per_minute: int = 50_000
    # Resiliencia bajo carga (fase 10.1), por despliegue y por proceso.
    max_concurrency: int = 16
    # Espera máxima por cuota o por hueco antes de rechazar (backpressure). None = sin límite.
    max_queue_seconds: float | None = 10.0
    circuit_failure_threshold: int = 5
    circuit_reset_seconds: float = 30.0
    # Un Retry-After más largo no se espera: se salta de proveedor o se devuelve al cliente.
    max_retry_after_seconds: float = 5.0

    @field_validator("fallback_providers", mode="before")
    @classmethod
    def _split_providers(cls, value: object) -> object:
        if isinstance(value, str):
            return tuple(part.strip() for part in value.split(",") if part.strip())
        return value


class PostgresSettings(BaseModel):
    host: str = "127.0.0.1"
    port: int = 5432
    user: str = "genaipocs"
    password: SecretStr = SecretStr("")
    database: str = "genaipocs"
    # 4.P2: PostgreSQL gestionado sin contraseña. `password` = contraseña estática (local);
    # `azure` (Entra ID), `aws` (token IAM de RDS/Aurora) o `gcp` (IAM de AlloyDB) ponen el token
    # de la identidad del proceso como contraseña de cada conexión nueva.
    auth: Literal["password", "azure", "aws", "gcp"] = "password"
    # `prefer` = lo de libpq por defecto (Docker sin TLS). Con token, `require` o `verify-full`.
    ssl: Literal["prefer", "require", "verify-full"] = "prefer"
    ssl_root_cert: str = ""  # CA para `verify-full` (RDS y AlloyDB firman con CA propias)
    aws_region: str = "eu-north-1"  # Firma del token IAM de RDS
    aws_profile: str = ""
    # Índice ANN de `knowledge_chunks` (scripts/provision_vector_index.py); fija los parámetros
    # de sesión de PgRetrieval: hnsw (pgvector, Aurora), diskann (Flexible Server), scann (AlloyDB).
    vector_index: Literal["hnsw", "diskann", "scann"] = "hnsw"

    @model_validator(mode="after")
    def _check_auth(self) -> Self:
        if self.auth != "password":
            if self.password.get_secret_value():
                raise ValueError(f"Con POSTGRES__AUTH={self.auth}, POSTGRES__PASSWORD va vacía")
            if self.ssl == "prefer":
                raise ValueError(
                    "El token viaja como contraseña: POSTGRES__SSL=require|verify-full"
                )
        if self.ssl_root_cert and self.ssl != "verify-full":
            raise ValueError("POSTGRES__SSL_ROOT_CERT solo se usa con POSTGRES__SSL=verify-full")
        return self

    def dsn(self, driver: str = "postgresql+asyncpg") -> str:
        password = quote(self.password.get_secret_value(), safe="")
        return f"{driver}://{self.user}:{password}@{self.host}:{self.port}/{self.database}"


class RabbitMQSettings(BaseModel):
    host: str = "127.0.0.1"
    port: int = 5672
    user: str = "genaipocs"
    password: SecretStr = SecretStr("")

    def url(self) -> str:
        password = quote(self.password.get_secret_value(), safe="")
        return f"amqp://{self.user}:{password}@{self.host}:{self.port}/"


class ScaleRedisSettings(BaseModel):
    """Redis de la fase 10 (rate limiting y caché semántica), distinto del de Langfuse.

    Sirve igual para Redis 8 y para Valkey (Memorystore for Valkey en GCP, 10.G2; ElastiCache
    con Valkey en AWS): el código se limita a lo que admiten los dos.
    """

    host: str = "127.0.0.1"
    port: int = 6380
    db: int = 0
    password: SecretStr = SecretStr("")
    timeout_seconds: float = 0.25
    max_connections: int = 64
    # password: `AUTH` con `password` (Redis/Valkey en Docker). gcp_iam: Memorystore con IAM
    # auth; la contraseña es un token de acceso de Google (1 h), pedido en cada conexión nueva.
    auth: Literal["password", "gcp_iam"] = "password"
    # TLS en tránsito (Memorystore con `SERVER_AUTHENTICATION`): CA del servidor en PEM.
    tls: bool = False
    tls_ca_file: str = ""


class RateLimitSettings(BaseModel):
    # memory: por proceso (tests y una réplica). redis: compartido por todas las réplicas.
    backend: Literal["memory", "redis"] = "memory"
    # Hash tag: todas las claves en el mismo slot de un Redis en clúster (scripts multiclave).
    key_prefix: str = "{genaipocs-rl}"
    # Peticiones por minuto y usuario según el plan (ráfaga = el mismo número).
    anonymous_per_minute: int = 5
    public_per_minute: int = 20
    internal_per_minute: int = 120


class SemanticCacheSettings(BaseModel):
    enabled: bool = True
    # memory: por proceso. redis: compartida entre réplicas (Redis 8, índice vectorial).
    backend: Literal["memory", "redis"] = "memory"
    # Similitud coseno mínima. Depende del modelo de embeddings: vacío = la calibrada para el
    # que se use (`CALIBRATED_THRESHOLDS`, medida con `rag_evals.semantic_cache`).
    threshold: float | None = None
    ttl_seconds: int = 3600
    candidates: int = 5
    # Subirla (al reindexar o cambiar una política) invalida toda la caché sin recorrerla.
    index_version: str = "v1"
    # Sin *hash tag* (a diferencia del rate limiter): Valkey no lo admite en el prefijo del índice.
    key_prefix: str = "genaipocs-sc"


class CostsSettings(BaseModel):
    """Moneda de los costes (14 A.4): todo lo que se muestra o se usa como tope, en euros.

    Los precios de los modelos siguen en dólares (así los publican los proveedores); este tipo los
    convierte en informes, presupuestos (`--budget-eur`), métricas y alertas.
    """

    eur_per_usd: Decimal = Decimal("0.91")
    rate_date: str = "2026-12-08"  # fecha del tipo: aparece en cada informe

    def exchange_rate(self) -> ExchangeRate:
        from genaipocs_core.application.llm.pricing import ExchangeRate

        return ExchangeRate(self.eur_per_usd, self.rate_date)


class LangfuseSettings(BaseModel):
    host: str = "http://127.0.0.1:3000"
    public_key: str = ""
    secret_key: SecretStr = SecretStr("")


class LlmopsSettings(BaseModel):
    """MLflow gestionado para los A/B (12.P3; `experiment run --tracker sagemaker|azureml`).

    Vacíos = esos trackers no se pueden usar (el local, `--tracker mlflow`, no los necesita)."""

    # ARN de la MLflow App serverless de SageMaker (salida `sagemaker_mlflow_app_arn`):
    # arn:aws:sagemaker:<región>:<cuenta>:mlflow-app/<id>. Credenciales de BEDROCK__PROFILE.
    sagemaker_mlflow_arn: str = ""
    # URI de MLflow del workspace de Azure ML (salida `azureml_mlflow_tracking_uri`, o
    # `az ml workspace show --query mlflow_tracking_uri`): azureml://<región>.api.azureml.ms/...
    azureml_mlflow_uri: str = ""


class TelemetrySettings(BaseModel):
    """OpenTelemetry (fase 11). Por defecto no se exporta nada."""

    # none: sin trazas. console: a stdout (depurar). otlp: al collector (OTLP/HTTP).
    exporter: Literal["none", "console", "otlp"] = "none"
    # Collector local (perfil `telemetry`); en la nube, el sidecar de ADOT o del Azure Monitor.
    otlp_endpoint: str = "http://127.0.0.1:4318"
    # Vacío = el nombre que pase el servicio al arrancar.
    service_name: str = ""
    # Muestreo en la cabeza, respetando la decisión del padre (ParentBased). 1.0 = todo.
    sample_ratio: float = Field(default=1.0, ge=0.0, le=1.0)
    # Guardar prompts y respuestas en los spans (redactados). Más PII y más volumen: opt-in.
    capture_content: bool = False
    # Canal de evaluación (12.P6): nombre del agente (`gen_ai.agent.name`) cuyas llamadas al
    # modelo emiten, redactadas, un evento `gen_ai.client.inference.operation.details` por el
    # pipeline de logs (scope `genaipocs.evaluation`). Es lo que leen AgentCore Evaluations y los
    # Online Monitors. Los spans siguen sin contenido. Vacío = apagado.
    eval_agent: str = ""
    # Cada cuánto se envían las métricas al collector (fase 11.4).
    metrics_interval_seconds: float = Field(default=15.0, gt=0)
    # text: para leer en local. json: una línea JSON con trace_id/span_id (Azure, AWS).
    # gcp: JSON con los campos que Cloud Logging enlaza con Cloud Trace (11.G3; usa GCP__PROJECT).
    log_format: Literal["text", "json", "gcp"] = "text"
    log_level: str = "INFO"


class SqsSettings(BaseModel):
    region: str = "eu-north-1"
    profile: str | None = None
    # Solo en local (ElasticMQ). Vacío = AWS real con credenciales del perfil/rol IAM.
    endpoint_url: str | None = None
    wait_time_s: int = 10  # Long polling: menos peticiones vacías (= menos coste).


class ServiceBusSettings(BaseModel):
    # Nube: namespace + Entra ID (Managed Identity), sin claves.
    fully_qualified_namespace: str = ""
    # Solo para el emulador local (su clave es pública y fija).
    connection_string: SecretStr | None = None
    max_wait_s: int = 5


class KafkaSettings(BaseModel):
    """Log tipo Kafka (3.P6): Event Hubs, MSK y GCP Managed Kafka por el mismo protocolo.

    Por defecto, el emulador de Event Hubs (`docker compose --profile eventhubs up -d`): SASL PLAIN
    con `$ConnectionString` y la cadena de conexión pública del emulador. En la nube, SASL_SSL.
    """

    bootstrap_servers: str = "127.0.0.1:9092"
    security_protocol: Literal["PLAINTEXT", "SASL_PLAINTEXT", "SASL_SSL"] = "SASL_PLAINTEXT"
    sasl_mechanism: Literal["PLAIN", "OAUTHBEARER"] = "PLAIN"
    sasl_username: str = "$ConnectionString"
    # Solo para el emulador (su clave es pública y fija). En la nube, sin claves (3.P7).
    sasl_password: SecretStr | None = None
    # OAUTHBEARER sin claves (3.P7): token de Entra ID (Event Hubs), firma IAM de MSK o token de
    # Google (Managed Kafka). Vacío con PLAIN.
    oauth_provider: Literal["", "azure", "aws", "gcp"] = ""
    aws_region: str = "eu-north-1"
    aws_profile: str | None = None
    # GCP con ADC de usuario: el correo de quien se conecta (con cuenta de servicio, vacío).
    gcp_principal: str = ""
    # Vacío = `<tema>.worker`. Un grupo nuevo lee el log desde el principio (relectura).
    consumer_group: str = ""
    # Campo del mensaje que hace de clave: misma clave, misma partición y, por tanto, en orden.
    key_field: str = "document_id"


class AzureSearchSettings(BaseModel):
    endpoint: str = ""  # https://<servicio>.search.windows.net
    index_name: str = "knowledge"
    # None => Entra ID (rol "Search Index Data Contributor"), sin claves.
    api_key: SecretStr | None = None


class CosmosSettings(BaseModel):
    """Cosmos DB for NoSQL como almacén y buscador del carril B (pasada 4.P4)."""

    # https://<cuenta>.documents.azure.com:443/ (Entra ID, sin claves) o el emulador vNext
    # (http://127.0.0.1:8081/, perfil `cosmos`).
    endpoint: str = ""
    # Emulador: no comprueba la autenticación (clave ficticia), sin full-text ni híbrida y con
    # distancia exacta (su DiskANN filtra después del TOP k).
    emulator: bool = False
    database: str = "genaipocs"
    container: str = "knowledge"

    @model_validator(mode="after")
    def _emulator_is_local(self) -> Self:
        if self.emulator and urlsplit(self.endpoint).hostname not in ("127.0.0.1", "localhost"):
            raise ValueError(
                "COSMOS__EMULATOR solo con un endpoint local (http://127.0.0.1:8081/)."
            )
        return self


class S3VectorsSettings(BaseModel):
    region: str = "eu-north-1"
    profile: str | None = None
    bucket_name: str = "genaipocs-knowledge-vectors"
    index_name: str = "knowledge"


class DynamoDbSettings(BaseModel):
    """Checkpointer de LangGraph en DynamoDB (13.4): tabla `checkpoints.tf`, bajo demanda."""

    region: str = "eu-north-1"
    profile: str | None = None
    table_name: str = "genaipocs-dev-checkpoints"
    endpoint_url: str | None = None
    # Caducidad de cada checkpoint (atributo `ttl` de la tabla): 7 días, para que no crezca.
    ttl_seconds: int = Field(default=604_800, ge=3_600)


class GcpVectorSearchSettings(BaseModel):
    """Agent Retrieval (antes Vector Search 2.0): carril B de GCP (3.G2)."""

    # Colección creada por Terraform (`vector_search.tf`, efímera con `vector_search_enabled`).
    collection: str = "knowledge"
    # Vacío = `GCP__REGION`.
    location: str = ""


class GcpFirestoreSettings(BaseModel):
    """Firestore como base vectorial sin coste de la capa base de GCP (15.3)."""

    # La base `(default)` es la única con capa gratuita (una por proyecto); la crea Terraform
    # (`firestore.tf`, `firestore_enabled`) con el índice vectorial de la colección.
    database: str = "(default)"
    collection: str = "knowledge"


class GcpRankingSettings(BaseModel):
    """Ranking API (Agent Search, API Discovery Engine) como reranker del carril B (4.G1).

    Equivalente de Bedrock Rerank: se paga por consulta y no tiene recurso que crear (usa la
    configuración `default_ranking_config` del proyecto)."""

    # `semantic-ranker-default-004`: el más preciso, 1024 tokens por registro. `fast-004` es
    # ~3 veces más rápido. Fijado (no `@latest`) para que un cambio de modelo sea deliberado.
    model: str = "semantic-ranker-default-004"
    location: str = "global"
    ranking_config: str = "default_ranking_config"


class GcpRagEngineSettings(BaseModel):
    """Carril A de GCP: RAG Engine desde Cloud Storage (3.G3). Salidas de `lane_a.tf`."""

    bucket: str = ""
    # Un corpus por nivel de ACL (`projects/.../ragCorpora/<id>`): el filtro por metadatos de
    # RAG Engine está en preview, así que la ACL se garantiza separando los documentos.
    public_corpus: str = ""
    internal_corpus: str = ""
    # Troceo del servicio, como en Bedrock KB (300 tokens con un 20 % de solape).
    chunk_size: int = Field(default=300, ge=100, le=2048)
    chunk_overlap: int = Field(default=60, ge=0)
    # Consulta (4.G2). Modelo de Gemini con la herramienta de retrieval de RAG Engine: vacío =
    # solo `retrieve` (como `BEDROCK_KB__GENERATION_MODEL_ARN`). Ubicación vacía = GCP__REGION:
    # el modelo debe servirse donde vive el corpus (se confirma en la nube).
    generation_model: str = ""
    generation_location: str = ""
    # Reordenar dentro de RAG Engine con la Ranking API (`semantic-ranker-default-004`). Vacío =
    # el orden del almacén (distancia coseno).
    rerank_model: str = ""

    def corpora(self) -> dict[str, str]:
        return {"public": self.public_corpus, "internal": self.internal_corpus}


class GcpAgentSearchSettings(BaseModel):
    """Carril A de GCP con Agent Search (antes Vertex AI Search; API Discovery Engine), 4.G3.

    Equivalente de Foundry IQ: búsqueda gestionada y respuestas con citas. Data store y motor
    los crea Terraform (`agent_search.tf`, `agent_search_enabled`)."""

    # Multirregión de Agent Search (`global`, `us` o `eu`): no hay regiones sueltas.
    location: str = "eu"
    data_store: str = "knowledge"
    engine: str = "knowledge-search"
    # Vacío = GCP_RAG_ENGINE__BUCKET: el mismo bucket del carril A, con otro prefijo.
    bucket: str = ""
    prefix: str = "agent-search"
    # Modelo de respuestas de `answer_query`: `stable` (fijado por Google) o una versión concreta.
    answer_model: str = "stable"


class GcpEvalSettings(BaseModel):
    """Carril A de las evals en GCP: Gen AI Evaluation Service (5.G2), como Foundry Evaluation.

    Sin recursos que crear: se paga por los tokens del juez (`roles/aiplatform.user`, ya en
    `identity.tf`)."""

    # Vacío = GCP__REGION. Las métricas v2 solo están donde se sirve Gemini 3.5 Flash.
    location: str = ""
    # `grounding_v2` juzga con Gemini 3.5 Flash y `grounding_v1` con Gemini 2.5 Flash.
    grounding_version: Literal["v1", "v2"] = "v2"
    # Juez de la métrica de relevancia propia. Vacío = GEMINI__JUDGE_MODEL (el del juez nativo,
    # para comparar 1:1, como Foundry Evaluation con `gpt-4.1`).
    relevance_judge_model: str = ""
    # Deja al servicio llevar el juez a otra región si la suya no lo sirve (residencia de datos).
    allow_cross_region_model: bool = False


class BedrockEvalSettings(BaseModel):
    """Carril A de las evals en AWS: Bedrock Evaluations (5.P), como Foundry Evaluation.

    Job asíncrono de RAG evaluation con respuestas propias (BYOI): el dataset y el resultado
    viven en S3 y el servicio asume un rol (`bedrock_evals.tf`). Se paga por los tokens del
    evaluador; el bucket y el rol no tienen coste en reposo."""

    # Vacía = BEDROCK__REGION (credenciales con BEDROCK__PROFILE).
    region: str = ""
    # Sonnet 4.5 (BEDROCK__JUDGE_MODEL_ID, el juez nativo) no está entre los evaluadores admitidos:
    # Sonnet 4.6, mismo nivel y distinto del generador. Juzga la fidelidad y la relevancia.
    evaluator_model_id: str = "eu.anthropic.claude-sonnet-4-6"
    # Salidas de Terraform (`bedrock_evals_bucket`, `bedrock_evals_role_arn`).
    bucket: str = ""
    prefix: str = "evals"
    role_arn: str = ""
    # Fiel si `Builtin.Faithfulness` >= este valor (0-1). Se calibra contra las etiquetas humanas
    # como el aprobado de Foundry; recalibrar no cuesta: `--job-arn` relee el resultado de S3.
    faithfulness_pass: float = Field(default=1.0, ge=0.0, le=1.0)
    poll_seconds: int = Field(default=30, ge=5)
    timeout_minutes: int = Field(default=90, ge=1)


class GcpAgentPlatformSettings(BaseModel):
    """Carril A del agente en GCP (7.G3): Agent Runtime + Sessions + Memory Bank.

    Dos instancias de Agent Runtime (`projects/.../reasoningEngines/<id>`, salidas de
    `agent_platform.tf`, 7.G4): una *standalone* sin código que solo aloja Sessions y Memory
    Bank, y la del agente desplegado en un contenedor (fase 15). Vacías = todo en memoria y el
    sabor `agentplatform` con su emulador local.
    """

    memory_engine: str = ""
    runtime_engine: str = ""


type AgentMemoryBackend = Literal["memory", "agentcore", "agentplatform", "foundry"]


class AgentMemorySettings(BaseModel):
    """Dónde viven los hilos y las preferencias del agente (7.P1, `memory_factory.py`).

    `memory` (por defecto, sin coste) · `agentcore` (AgentCore Memory, `AGENTCORE__MEMORY_ID`) ·
    `agentplatform` (Sessions + Memory Bank, `GCP_AGENT_PLATFORM__MEMORY_ENGINE`) · `foundry`
    (memoria de Foundry para las preferencias, `FOUNDRY_MEMORY__STORE`; los hilos siguen en
    memoria: en Azure el historial gestionado es la `conversation` del sabor `foundry`).
    """

    backend: AgentMemoryBackend = "memory"


class AgentCoreSettings(BaseModel):
    """Carril A del agente en AWS: la memoria de AgentCore (salida `agentcore_memory_id`) y el
    harness (7.P3, salida `agentcore_harness_arn`; vacío = el sabor `agentcore_harness` usa su
    emulador)."""

    memory_id: str = ""
    harness_arn: str = ""


class FoundryMemorySettings(BaseModel):
    """Almacén de memoria de Foundry (preview, 7.P): mismo proyecto que el agente
    (`FOUNDRY_IQ__PROJECT_ENDPOINT`). Lo crea `scripts/provision_foundry_memory.py`."""

    store: str = "genaipocs-preferences"
    # El almacén exige un modelo de chat y uno de embeddings (despliegues de `foundry.tf`). El de
    # chat solo trabajaría con la extracción automática (`update_memories`), que no se usa.
    chat_model: str = "gpt-5.6-luna"
    embedding_model: str = "text-embedding-3-small"
    # Retención de cada memoria: se renueva al cambiar la preferencia. Solo se fija al crear el
    # almacén (cambiarla exige recrearlo). 0 = sin caducidad.
    ttl_days: int = Field(default=365, ge=0)


class DocumentsSettings(BaseModel):
    """Origen y parsing de documentos del *claim-check* (pasada 3.P; `DOCUMENTS__*`).

    Local siempre; cada nube, solo si se configura su bucket o contenedor (salidas de Terraform).
    """

    # Única carpeta que el origen `file://` puede leer (los mensajes vienen de una cola).
    local_root: Path = Path("data/documents")
    # AWS (origen S3 y Bedrock Data Automation): región y perfil compartidos.
    aws_region: str = "eu-north-1"
    aws_profile: str | None = None
    s3_bucket: str = ""
    blob_account_url: str = ""  # https://<cuenta>.blob.core.windows.net (Entra ID)
    blob_container: str = "documents"
    # Solo Azurite (`UseDevelopmentStorage=true`); en Azure, vacío = Entra ID.
    blob_connection_string: SecretStr | None = None
    gcs_bucket: str = ""
    # local = Markdown, texto y HTML sin coste. Con coste por página (3.P2): azure (Document
    # Intelligence prebuilt-layout), aws (Bedrock Data Automation) y gcp (Layout Parser).
    parser: Literal["local", "azure", "aws", "gcp"] = "local"
    # Parsers gestionados: el mismo fichero no se paga dos veces (tabla `parsed_documents`).
    parse_cache: bool = True
    # https://<recurso>.cognitiveservices.azure.com (Entra ID: "Cognitive Services User").
    azure_endpoint: str = ""
    azure_model: str = "prebuilt-layout"
    # Proyecto de BDA (salida estándar en Markdown) y perfil de inferencia entre regiones de la UE
    # (`arn:aws:bedrock:<región>:<cuenta>:data-automation-profile/eu.data-automation-v1`).
    bda_project_arn: str = ""
    bda_profile_arn: str = ""
    # projects/<p>/locations/eu/processors/<id> (LAYOUT_PARSER_PROCESSOR); vacío = sin parser.
    gcp_processor: str = ""
    # Vacío = versión por defecto del procesador (v1.0 estable en `eu`).
    gcp_processor_version: str = ""


class AzureManagedIngestionSettings(BaseModel):
    """Carril A en Azure: indexer + skillset de AI Search que leen de Blob Storage."""

    # Con identidad gestionada (tier Basic o superior): "/subscriptions/.../storageAccounts/x".
    storage_resource_id: str = ""
    # Tier Free (sin identidad gestionada): connection string con clave de la cuenta.
    storage_connection_string: SecretStr | None = None
    storage_account_url: str = ""  # https://<cuenta>.blob.core.windows.net (subida del corpus)
    container: str = "knowledge-docs"
    prefix: str = "knowledge-managed"


class BedrockKnowledgeBaseSettings(BaseModel):
    """Carril A en AWS: Knowledge Base que sincroniza desde S3 hacia S3 Vectors."""

    region: str = "eu-north-1"
    profile: str | None = None
    docs_bucket: str = ""
    knowledge_base_id: str = ""
    data_source_id: str = ""
    # Modelo de RetrieveAndGenerate (ARN o inference profile); vacio = solo Retrieve.
    generation_model_arn: str = ""


class FoundryIQSettings(BaseModel):
    """Carril A en Azure: knowledge base de AI Search + agente de Foundry Agent Service."""

    # https://<recurso>.services.ai.azure.com/api/projects/<proyecto>
    project_endpoint: str = ""
    # Para crear la conexion MCP (ARM): /subscriptions/.../accounts/<recurso>/projects/<p>
    project_resource_id: str = ""
    knowledge_base: str = "knowledge-public-kb"
    knowledge_source: str = "knowledge-public-ks"
    connection: str = "knowledge-public-mcp"
    agent_name: str = "genaipocs-public-agent"
    agent_model: str = "gpt-5.6-terra"
    # Audiencia fija de la knowledge source (baseFilter) y del agente vinculado a ella.
    audience: tuple[str, ...] = ("public",)


class TicketingApiSettings(BaseModel):
    """API de la fase 1 consumida por tools y servidores MCP."""

    base_url: str = "http://127.0.0.1:8000"
    timeout_s: float = 5.0


class McpGatewayAuthSettings(BaseModel):
    """Token de entrada del gateway cuando no lo emite el IdP que firma los de los servidores.

    En Azure y AWS el mismo IdP (Entra ID, Cognito) emite el token del usuario y el de cada
    servidor. En GCP (fase 6.G2) el usuario llega con un ID token de Identity Platform y cada
    servidor recibe un JWT firmado por la cuenta de servicio del gateway (`signJwt`). Vacío = lo
    mismo que los servidores.
    """

    issuer: str = ""
    jwks_uri: str = ""
    audience: str = ""
    customer_claim: str = ""
    # Identity Platform autentica (CIAM) pero no emite scopes: con `false` el gateway solo exige
    # un usuario válido y es él quien decide qué scope recibe cada servidor.
    require_scopes: bool = True


class McpPartnerSettings(BaseModel):
    """OAuth saliente (3LO, pasada 6.P3): el gateway llama a la API de un partner en nombre del
    cliente y con su consentimiento. En local, el simulador `python -m genaipocs_mcp partner-sim`
    (puerto 8110). En la nube lo hacen AgentCore Identity, el credential manager de APIM o Agent
    Identity (ver `docs/fase-6-tools-mcp.md`)."""

    enabled: bool = False
    # La abre el navegador del cliente (pantalla de consentimiento del partner).
    authorize_url: str = "http://127.0.0.1:8110/oauth/authorize"
    # Las llama el gateway, servidor a servidor (en Docker, el nombre del servicio).
    token_url: str = "http://127.0.0.1:8110/oauth/token"
    api_url: str = "http://127.0.0.1:8110"
    client_id: str = "genaipocs-gateway"
    # Vacío = cliente público con PKCE (OAuth 2.1). En la nube, cliente confidencial.
    client_secret: SecretStr = SecretStr("")
    scopes: str = "points:read"
    # URL pública del gateway: de ella salen la URL de la elicitación y el callback que se
    # registra en el partner (`<public_url>/oauth/partner/callback`).
    public_url: str = "http://127.0.0.1:8100"
    authorization_ttl_s: int = Field(default=600, ge=60, le=3600)

    @property
    def redirect_url(self) -> str:
        return f"{self.public_url.rstrip('/')}/oauth/partner/callback"


class McpEntraSettings(BaseModel):
    """OBO de Entra ID en el gateway (S.6, parte 5): valores de `infra/terraform/azure-identity`."""

    tenant_id: str = ""
    client_id: str = ""
    # Solo para la prueba de extremo a extremo desde local (secreto de horas).
    client_secret: SecretStr = SecretStr("")
    # En Container Apps (14 B.8b), sin secreto: client ID de la identidad gestionada **asignada por
    # el usuario** cuyo token hace de aserción del gateway (credencial federada de su App
    # Registration). Entra no admite ahí la identidad asignada por el sistema.
    managed_identity_client_id: str = ""

    @model_validator(mode="after")
    def _one_client_credential(self) -> Self:
        if self.client_secret.get_secret_value() and self.managed_identity_client_id:
            raise ValueError(
                "MCP__ENTRA__CLIENT_SECRET y MCP__ENTRA__MANAGED_IDENTITY_CLIENT_ID son "
                "excluyentes."
            )
        return self


# Claim del usuario en Entra ID (S.6, parte 5): identifica al usuario, no al cliente.
ENTRA_USER_CLAIM = "oid"


# Emisor de los tokens de STS (`GetWebIdentityToken`): una URL por cuenta con este dominio.
STS_ISSUER_SUFFIX = ".tokens.sts.global.api.aws"
# Claim en el que el verificador de STS deja el cliente (en el token va en `request_tags`).
STS_CUSTOMER_CLAIM = "customer_id"
_ROLE_ARN = re.compile(r"arn:aws:iam::\d{12}:role/[\w+=,.@/-]+")


def is_role_arn(value: str) -> bool:
    """ARN completo de un rol de IAM: sin comodines, que aquí no se interpretan."""
    return _ROLE_ARN.fullmatch(value) is not None


# Emisor de los tokens v1 de un tenant concreto de Entra ID (`common` no vale: cualquier tenant).
_GUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_ENTRA_ISSUER = re.compile(rf"https://sts\.windows\.net/{_GUID}/")


def is_entra_issuer(value: str) -> bool:
    return _ENTRA_ISSUER.fullmatch(value) is not None


def is_object_id(value: str) -> bool:
    """Object ID de Entra (claim `oid`), en minúsculas como viene en el token."""
    return re.fullmatch(_GUID, value) is not None


class StsSettings(BaseModel):
    """Tokens de servicio en AWS sin claves (13.7): MCP__EXCHANGER=aws y A2A__IDENTITY=aws."""

    region: str = "eu-north-1"  # La operación solo existe en los endpoints regionales.
    profile: str = ""


class McpSettings(BaseModel):
    """Servidores MCP (fase 6) como resource servers OAuth 2.1 y URLs que usa el agente."""

    host: str = "127.0.0.1"
    # "none": identidad fija (dev_customer_id), solo en local. "jwt": bearer tokens validados.
    auth: Literal["none", "jwt"] = "none"
    dev_customer_id: str = ""
    # Authorization server: Entra ID / Cognito en la nube; emisor de desarrollo en local.
    issuer: str = "https://auth.genaipocs.local"
    jwks_uri: str = ""
    public_key_file: str = ""
    # Authorization server que anuncian los metadatos RFC 9728. Vacío = `issuer`. En GCP el
    # `iss` es el correo de la cuenta del gateway (no una URL) y el usuario se autentica con
    # Identity Platform: https://securetoken.google.com/<proyecto>.
    authorization_server: str = ""
    # Un audience por servidor: un token de `ticketing` no sirve en `refunds`.
    audience_template: str = "api://genaipocs-mcp/{server}"
    customer_claim: str = "sub"
    # URL pública para los metadatos RFC 9728 (/.well-known/oauth-protected-resource).
    public_url_template: str = "http://127.0.0.1:{port}"
    dev_private_key_file: str = ".secrets/mcp-dev-key.pem"
    servers: dict[str, str] = {
        "catalog": "http://127.0.0.1:8101/mcp",
        "ticketing": "http://127.0.0.1:8102/mcp",
        "refunds": "http://127.0.0.1:8103/mcp",
    }
    gateway_url: str = "http://127.0.0.1:8100/mcp"
    # Token por servidor en el gateway: "dev" (emisor local, solo ENVIRONMENT=local), "gcp"
    # (`signJwt` con la cuenta de servicio `signer_service_account`, fase 6.G2), "entra" (OBO,
    # S.6 parte 5) o "aws" (STS `GetWebIdentityToken` con el rol del gateway, 13.7).
    exchanger: Literal["dev", "gcp", "entra", "aws"] = "dev"
    entra: McpEntraSettings = McpEntraSettings()
    # Del usuario del IdP al cliente de Genaipocs (S.6, parte 5). Entra no lleva el
    # `customer_id` en el token: con `customer_claim=oid`, el servidor lo busca aquí y, si el
    # usuario no está, rechaza la llamada. Vacío = el claim ya es el cliente (local, Cognito y
    # GCP). JSON: MCP__IDENTITY_LINKS='{"<oid>": "cus_1"}'.
    identity_links: dict[str, str] = {}
    signer_service_account: str = ""
    # Servidores en AWS (13.7): único rol cuyos tokens de STS se aceptan. El emisor es de toda la
    # cuenta; sin esto, cualquier rol con el permiso podría hacerse pasar por el gateway.
    gateway_role_arn: str = ""
    # Vida del token por servidor: corta, se pide uno nuevo en cada conexión del gateway.
    exchange_ttl_s: int = Field(default=300, ge=60, le=3600)
    gateway_auth: McpGatewayAuthSettings = McpGatewayAuthSettings()
    partner: McpPartnerSettings = McpPartnerSettings()

    def audience(self, server: str) -> str:
        return self.audience_template.format(server=server)

    @model_validator(mode="after")
    def _oid_needs_identity_links(self) -> Self:
        # El `oid` de Entra nunca es un `customer_id`: sin vínculos, el servidor pediría los datos
        # del `oid` como si fuera un cliente (medido en la 14 B.7: la API respondía 422). `sub` no
        # se comprueba: en local, Cognito y GCP es el cliente.
        claims = {self.customer_claim, self.gateway_customer_claim}
        if self.auth == "jwt" and ENTRA_USER_CLAIM in claims and not self.identity_links:
            raise ValueError(
                f"MCP__CUSTOMER_CLAIM={ENTRA_USER_CLAIM} necesita MCP__IDENTITY_LINKS con el "
                'cliente de cada usuario (\'{"<oid>": "cus_1"}\'): el oid de Entra no es cliente.'
            )
        return self

    @model_validator(mode="after")
    def _sts_tokens_need_the_gateway_role(self) -> Self:
        if self.auth != "jwt":
            return self
        if self.issuer.rstrip("/").endswith(STS_ISSUER_SUFFIX) and not self.gateway_role_arn:
            raise ValueError(
                "MCP__ISSUER de STS necesita MCP__GATEWAY_ROLE_ARN: el emisor es de toda la cuenta."
            )
        if self.gateway_role_arn and not is_role_arn(self.gateway_role_arn):
            raise ValueError("MCP__GATEWAY_ROLE_ARN es el ARN completo del rol, sin comodines.")
        if self.gateway_role_arn and self.customer_claim != STS_CUSTOMER_CLAIM:
            raise ValueError(
                f"Con MCP__GATEWAY_ROLE_ARN, MCP__CUSTOMER_CLAIM={STS_CUSTOMER_CLAIM}: el `sub` de "
                "los tokens de STS es el rol, no el cliente."
            )
        return self

    @property
    def gateway_customer_claim(self) -> str:
        return self.gateway_auth.customer_claim or self.customer_claim


class A2ASettings(BaseModel):
    """Especialistas como microservicios A2A (fase 9.5): mismo modelo OAuth que MCP.

    Los tokens son de servicio a servicio: el `sub` es quien llama (el orquestador), no el
    cliente. La identidad del cliente viaja en el traspaso, que solo acepta llamantes de la lista.
    """

    # dev: JWT de servicio del emisor local (scope `cases:handle`, `sub` en la lista).
    # gcp (9.G4): ID tokens de Google (sin scope; `email` de la cuenta de servicio en la lista).
    # aws (13.7): JWT de STS (sin scope; ARN del rol del orquestador en la lista).
    # azure (14 B): token de Entra ID de una identidad gestionada (`scope` es un app role; object
    # ID de la identidad del orquestador en la lista).
    identity: Literal["dev", "gcp", "aws", "azure"] = "dev"
    # Solo azure y solo en el orquestador: client ID de su identidad asignada por el usuario.
    managed_identity_client_id: str = ""
    issuer: str = "https://auth.genaipocs.local"
    jwks_uri: str = ""
    public_key_file: str = ""
    # Un audience por especialista: un token para `creative` no sirve en `refunds`.
    audience_template: str = "api://genaipocs-agents/{specialist}"
    scope: str = "cases:handle"
    allowed_callers: list[str] = ["svc-orchestrator"]
    # Identidad del orquestador en los tokens que emite el emisor de desarrollo.
    caller_id: str = "svc-orchestrator"
    dev_private_key_file: str = ".secrets/mcp-dev-key.pem"
    urls: dict[str, str] = {
        "refunds": "http://127.0.0.1:8201",
        "creative": "http://127.0.0.1:8202",
        "knowledge": "http://127.0.0.1:8203",
    }
    timeout_s: float = 120.0

    def audience(self, specialist: str) -> str:
        return self.audience_template.format(specialist=specialist)


class GuardrailsSettings(BaseModel):
    """Fase 8.4: escudo de contenido y detector de PII del harness."""

    # heuristic: local y sin coste. azure: Content Safety. bedrock: Bedrock Guardrails.
    # gcp: Model Armor (8.G1).
    shield: Literal["heuristic", "azure", "bedrock", "gcp"] = "heuristic"
    # presidio exige `uv sync --all-packages --extra pii`. gcp: Sensitive Data Protection (8.G2).
    # azure: Azure Language (8.P1). aws: Amazon Comprehend (8.P2). Los tres de nube se unen a los
    # patrones con checksum (lo que el servicio no conoce, como el NIF/NIE en Comprehend).
    pii: Literal["regex", "presidio", "gcp", "azure", "aws"] = "regex"
    # False = si el escudo no responde, se bloquea (falla cerrado).
    fail_open: bool = False
    # Tope de euros por conversación (LLM06, S.6): con él agotado, el agente no se llama y
    # responde que escale a una persona. None = sin tope. 0,50 € son decenas de turnos.
    conversation_budget_eur: Decimal | None = Decimal("0.50")
    # Interruptor de parada (ASI10, S.6): agentes que no atienden (por nombre de su spec).
    # JSON: GUARDRAILS__DISABLED_AGENTS='["booking-agent"]'.
    disabled_agents: frozenset[str] = frozenset()


class ContentSafetySettings(BaseModel):
    endpoint: str = ""  # https://<recurso>.cognitiveservices.azure.com
    # None => Entra ID (rol "Cognitive Services User"), sin claves.
    api_key: SecretStr | None = None


class AzureLanguageSettings(BaseModel):
    """Azure Language (PII de texto) como detector de PII del harness (8.P1).

    Cuenta `TextAnalytics` de `language.tf` (F0: 5.000 registros de texto al mes gratis; un
    registro = 1.000 caracteres)."""

    endpoint: str = ""  # https://<recurso>.cognitiveservices.azure.com
    # None => Entra ID (rol "Cognitive Services Language Reader"), sin claves.
    api_key: SecretStr | None = None
    # Confianza mínima de una entidad. 0,8 equivale al LIKELY de SDP; lo estructurado que quede
    # por debajo lo cubren los patrones con checksum. Se calibra en la nube.
    min_score: float = Field(default=0.8, ge=0.0, le=1.0)
    # Si no responde a tiempo, el filtro redacta con patrones (`pii_fallback`).
    timeout_seconds: float = Field(default=5.0, gt=0)


class ComprehendSettings(BaseModel):
    """Amazon Comprehend (`DetectPiiEntities`) como detector de PII del harness (8.P2).

    Sin recursos: solo el permiso `comprehend:DetectPiiEntities` (`comprehend_pii_enabled` en
    Terraform). 0,0001 $ por 100 caracteres con un mínimo de 300 por llamada; 5 M de caracteres
    al mes gratis durante 12 meses."""

    region: str = "eu-north-1"
    profile: str | None = None
    # Confianza mínima, como `AZURE_LANGUAGE__MIN_SCORE` (se calibra en la nube).
    min_score: float = Field(default=0.8, ge=0.0, le=1.0)
    # Conexión y lectura, sin reintentos: si no responde a tiempo, patrones (`pii_fallback`).
    timeout_seconds: float = Field(default=5.0, gt=0)


class BedrockGuardrailSettings(BaseModel):
    region: str = "eu-north-1"
    profile: str | None = None
    guardrail_id: str = ""
    version: str = "DRAFT"


class GcpModelArmorSettings(BaseModel):
    """Plantilla de Model Armor del harness (8.G1), creada por `model_armor.tf`.

    Sin coste en reposo: 2 M de tokens al mes gratis por proyecto y 0,10 $ por millón después
    (prompts y respuestas evaluados)."""

    # Id de la plantilla (output `guardrails_env`). Vacío = el escudo `gcp` no se puede usar.
    template: str = ""
    # Región de la plantilla y de su endpoint regional. Vacío = GCP__REGION.
    location: str = ""
    # Tiempo máximo por llamada: el escudo está en el camino de cada turno.
    timeout_seconds: float = Field(default=5.0, gt=0)


class GcpSensitiveDataSettings(BaseModel):
    """Sensitive Data Protection (antes Cloud DLP) como detector de PII del harness (8.G2).

    Sin recursos obligatorios: se paga por bytes inspeccionados (3 $/GB, 1 GB gratis al mes,
    mínimo de 1 KB por llamada)."""

    # Región de procesamiento (residencia de datos). Vacío = GCP__REGION.
    location: str = ""
    # Id de la plantilla de inspección (`model_armor.tf`, 8.G3). Vacío = los infoTypes por
    # defecto del detector (los mismos que Presidio).
    inspect_template: str = ""
    # Verosimilitud mínima sin plantilla. LIKELY: con POSSIBLE, `PERSON_NAME` marcaría nombres
    # de artistas y de eventos (se calibra en la nube).
    min_likelihood: Literal["POSSIBLE", "LIKELY", "VERY_LIKELY"] = "LIKELY"
    # Si no responde a tiempo, el filtro redacta con patrones (`pii_fallback`).
    timeout_seconds: float = Field(default=5.0, gt=0)


# ---------- Configuración remota del entorno (fase 14 A.11) ----------


class AppConfigBootstrap(BaseSettings):
    """Dónde está el almacén de configuración del entorno: `APP_CONFIG__ENDPOINT` (y, para una
    variante, `APP_CONFIG__LABEL`). Solo de variables de entorno, nunca del `.env`: apuntar a la
    nube es una decisión explícita de cada ejecución (o un ajuste de la app desplegada)."""

    model_config = SettingsConfigDict(
        env_prefix="APP_CONFIG__", env_ignore_empty=True, extra="ignore"
    )

    endpoint: str = ""
    label: str = ""


_configuration_override: ConfigurationSource | None = None
_configuration_cache: dict[tuple[str, str], Mapping[str, object]] = {}


def set_configuration_source(source: ConfigurationSource | None) -> None:
    """Fija el almacén de configuración (tests, scripts) en lugar del de `APP_CONFIG__ENDPOINT`.
    `None` vuelve al comportamiento normal. Vacía la caché en los dos casos."""
    global _configuration_override
    _configuration_override = source
    _configuration_cache.clear()


def remote_configuration() -> Mapping[str, object]:
    """Claves del almacén del entorno, leídas una sola vez por proceso (App Configuration Free
    admite 1000 peticiones al día). Vacío si no hay almacén."""
    if _configuration_override is not None:
        cache_key = ("override", str(id(_configuration_override)))
        source: ConfigurationSource = _configuration_override
    else:
        bootstrap = AppConfigBootstrap()
        if not bootstrap.endpoint:
            return {}
        cache_key = (bootstrap.endpoint, bootstrap.label)
        if cache_key in _configuration_cache:
            return _configuration_cache[cache_key]
        from genaipocs_core.adapters.azure_app_configuration import (
            AzureAppConfigurationSource,
        )

        source = AzureAppConfigurationSource(bootstrap.endpoint, label=bootstrap.label)
    if cache_key not in _configuration_cache:
        _configuration_cache[cache_key] = source.load()
    return _configuration_cache[cache_key]


def nest_configuration(values: Mapping[str, object], env_prefix: str = "") -> dict[str, Any]:
    """`{"AZURE_SEARCH:ENDPOINT": v}` -> `{"azure_search": {"endpoint": v}}`, la misma forma que
    `AZURE_SEARCH__ENDPOINT`. Con prefijo (`INDEXER__`), solo sus claves (`INDEXER:BROKER`) y sin
    él. Como `env_ignore_empty`, un valor vacío equivale a no tener la clave."""
    prefix = env_prefix.upper().replace("__", KEY_SEPARATOR)
    nested: dict[str, Any] = {}
    for raw_key, value in values.items():
        key = raw_key.upper()
        if prefix:
            if not key.startswith(prefix):
                continue
            key = key[len(prefix) :]
        if value == "" or not key:
            continue
        parts = [part.lower() for part in key.split(KEY_SEPARATOR)]
        node = nested
        for part in parts[:-1]:
            child = node.setdefault(part, {})
            if not isinstance(child, dict):
                raise ValueError(f"La clave {raw_key!r} choca con el valor plano de {part!r}")
            node = child
        if isinstance(node.get(parts[-1]), dict):
            raise ValueError(f"La clave {raw_key!r} choca con un grupo de claves")
        node[parts[-1]] = value
    return nested


class RemoteConfigurationSource(PydanticBaseSettingsSource):
    """Fuente de Pydantic Settings con las claves del almacén del entorno (14 A.11).

    Orden (de más a menos prioridad): argumentos, variables de entorno, almacén remoto, `.env`,
    valores por defecto. Una variable del shell sigue pudiendo cambiar un valor en una ejecución,
    pero el `.env` local no tapa al entorno de la nube al que se apunta, ni se mezcla en los grupos
    que el almacén define (`_DotEnvOutsideRemoteGroups`).
    """

    def __init__(self, settings_cls: type[BaseSettings], values: Mapping[str, object]) -> None:
        super().__init__(settings_cls)
        nested = nest_configuration(values, str(settings_cls.model_config.get("env_prefix", "")))
        self._values = {k: v for k, v in nested.items() if k in settings_cls.model_fields}

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return self._values.get(field_name), field_name, False

    def __call__(self) -> dict[str, Any]:
        return dict(self._values)


class _DotEnvOutsideRemoteGroups(PydanticBaseSettingsSource):
    """El `.env` sin los grupos que define el almacén (14 A.11). Un grupo es del entorno o del
    `.env`, nunca mezclado: con `POSTGRES:AUTH=azure` del almacén, el `POSTGRES__PASSWORD` local
    del `.env` daría una configuración imposible. Las variables del shell sí se mezclan: son una
    decisión explícita de la ejecución."""

    def __init__(
        self,
        settings_cls: type[BaseSettings],
        dotenv: PydanticBaseSettingsSource,
        remote_groups: set[str],
    ) -> None:
        super().__init__(settings_cls)
        self._dotenv = dotenv
        self._remote_groups = remote_groups

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        return {k: v for k, v in self._dotenv().items() if k not in self._remote_groups}


def with_remote_configuration(
    settings_cls: type[BaseSettings],
    init_settings: PydanticBaseSettingsSource,
    env_settings: PydanticBaseSettingsSource,
    dotenv_settings: PydanticBaseSettingsSource,
    file_secret_settings: PydanticBaseSettingsSource,
) -> tuple[PydanticBaseSettingsSource, ...]:
    """Cuerpo de `settings_customise_sources` para cualquier `BaseSettings` del repo."""
    remote = RemoteConfigurationSource(settings_cls, remote_configuration())
    remote_groups = set(remote())
    return (
        init_settings,
        env_settings,
        remote,
        _DotEnvOutsideRemoteGroups(settings_cls, dotenv_settings, remote_groups)
        if remote_groups
        else dotenv_settings,
        file_secret_settings,
    )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        # `CLAVE=` vacía en .env equivale a no definirla (se usa el valor por defecto).
        env_ignore_empty=True,
        extra="ignore",
        # Un error de arranque va a los logs, y Pydantic imprime la entrada sin validar: un secreto
        # saldría en claro, antes de ser `SecretStr`.
        hide_input_in_errors=True,
    )

    environment: Literal["local", "dev", "pro"] = "local"
    llm_provider: LLMProvider = LLMProvider.AZURE
    azure_openai: AzureOpenAISettings = AzureOpenAISettings()
    bedrock: BedrockSettings = BedrockSettings()
    gcp: GcpSettings = GcpSettings()
    gemini: GeminiSettings = GeminiSettings()
    llm_gateway: LLMGatewaySettings = LLMGatewaySettings()
    postgres: PostgresSettings = PostgresSettings()
    rabbitmq: RabbitMQSettings = RabbitMQSettings()
    sqs: SqsSettings = SqsSettings()
    service_bus: ServiceBusSettings = ServiceBusSettings()
    pubsub: PubSubSettings = PubSubSettings()
    kafka: KafkaSettings = KafkaSettings()
    azure_search: AzureSearchSettings = AzureSearchSettings()
    cosmos: CosmosSettings = CosmosSettings()
    s3_vectors: S3VectorsSettings = S3VectorsSettings()
    dynamodb: DynamoDbSettings = DynamoDbSettings()
    gcp_vector_search: GcpVectorSearchSettings = GcpVectorSearchSettings()
    gcp_firestore: GcpFirestoreSettings = GcpFirestoreSettings()
    gcp_ranking: GcpRankingSettings = GcpRankingSettings()
    gcp_rag_engine: GcpRagEngineSettings = GcpRagEngineSettings()
    gcp_agent_search: GcpAgentSearchSettings = GcpAgentSearchSettings()
    gcp_eval: GcpEvalSettings = GcpEvalSettings()
    bedrock_eval: BedrockEvalSettings = BedrockEvalSettings()
    gcp_agent_platform: GcpAgentPlatformSettings = GcpAgentPlatformSettings()
    agent_memory: AgentMemorySettings = AgentMemorySettings()
    agentcore: AgentCoreSettings = AgentCoreSettings()
    foundry_memory: FoundryMemorySettings = FoundryMemorySettings()
    documents: DocumentsSettings = DocumentsSettings()
    azure_managed: AzureManagedIngestionSettings = AzureManagedIngestionSettings()
    bedrock_kb: BedrockKnowledgeBaseSettings = BedrockKnowledgeBaseSettings()
    foundry_iq: FoundryIQSettings = FoundryIQSettings()
    ticketing_api: TicketingApiSettings = TicketingApiSettings()
    sts: StsSettings = StsSettings()
    mcp: McpSettings = McpSettings()
    a2a: A2ASettings = A2ASettings()
    guardrails: GuardrailsSettings = GuardrailsSettings()
    content_safety: ContentSafetySettings = ContentSafetySettings()
    azure_language: AzureLanguageSettings = AzureLanguageSettings()
    comprehend: ComprehendSettings = ComprehendSettings()
    bedrock_guardrail: BedrockGuardrailSettings = BedrockGuardrailSettings()
    gcp_model_armor: GcpModelArmorSettings = GcpModelArmorSettings()
    gcp_sensitive_data: GcpSensitiveDataSettings = GcpSensitiveDataSettings()
    costs: CostsSettings = CostsSettings()
    langfuse: LangfuseSettings = LangfuseSettings()
    llmops: LlmopsSettings = LlmopsSettings()
    telemetry: TelemetrySettings = TelemetrySettings()
    scale_redis: ScaleRedisSettings = ScaleRedisSettings()
    rate_limit: RateLimitSettings = RateLimitSettings()
    semantic_cache: SemanticCacheSettings = SemanticCacheSettings()
    simulated_llm: SimulatedLLMSettings = SimulatedLLMSettings()

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # 14 A.11: con APP_CONFIG__ENDPOINT, las claves del entorno salen de App Configuration.
        return with_remote_configuration(
            settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings
        )

    def pubsub_project(self) -> str:
        """Proyecto de Pub/Sub: el suyo si se fija, si no el del proyecto de GCP."""
        return self.pubsub.project or self.gcp.project

    def price_table(self) -> PriceTable:
        """Precios de los modelos con Gemini en la ubicación que se usa de verdad. La Developer
        API (`GEMINI__ENTERPRISE=false`) no tiene ubicación: precio `global`."""
        from genaipocs_core.application.llm.pricing import GEMINI_GLOBAL_LOCATION, PriceTable

        gemini = self.gemini
        return PriceTable(
            gemini_location=gemini.location if gemini.enterprise else GEMINI_GLOBAL_LOCATION
        )

    def provider_chain(self) -> list[LLMProvider]:
        """Proveedor principal seguido de los de respaldo, en orden y sin repetir ninguno."""
        chain = [self.llm_provider]
        for provider in self.llm_gateway.fallback_providers:
            if provider not in chain:
                chain.append(provider)
        return chain


@lru_cache
def get_settings() -> Settings:
    return Settings()
