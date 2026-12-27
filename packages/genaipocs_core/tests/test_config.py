from __future__ import annotations

import os

import pytest
from pydantic import ValidationError

from genaipocs_core.config import LLMProvider, McpGatewayAuthSettings, McpSettings, Settings


def test_settings_read_nested_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "aws")
    monkeypatch.setenv("BEDROCK__REGION", "us-east-1")
    monkeypatch.setenv("POSTGRES__PASSWORD", "p@ss/word")

    settings = Settings(_env_file=None)

    assert settings.llm_provider is LLMProvider.AWS
    assert settings.bedrock.region == "us-east-1"
    assert settings.postgres.dsn().endswith("genaipocs:p%40ss%2Fword@127.0.0.1:5432/genaipocs")


def test_cosmos_emulator_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("COSMOS__DATABASE", "COSMOS__CONTAINER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("COSMOS__ENDPOINT", "http://127.0.0.1:8081/")
    monkeypatch.setenv("COSMOS__EMULATOR", "true")

    cosmos = Settings(_env_file=None).cosmos

    assert (cosmos.emulator, cosmos.database, cosmos.container) == (True, "genaipocs", "knowledge")


def test_managed_postgres_without_password_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {
        "POSTGRES__HOST": "genaipocs.postgres.database.azure.com",
        "POSTGRES__USER": "id-retrieval",
        "POSTGRES__AUTH": "azure",
        "POSTGRES__SSL": "verify-full",
        "POSTGRES__VECTOR_INDEX": "diskann",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("POSTGRES__PASSWORD", raising=False)

    postgres = Settings(_env_file=None).postgres

    assert (postgres.auth, postgres.ssl, postgres.vector_index) == (
        "azure",
        "verify-full",
        "diskann",
    )
    assert postgres.dsn().endswith(
        "id-retrieval:@genaipocs.postgres.database.azure.com:5432/genaipocs"
    )


def test_secrets_are_masked_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES__PASSWORD", "supersecret")

    settings = Settings(_env_file=None)

    assert "supersecret" not in repr(settings)


def test_empty_values_fall_back_to_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AZURE_OPENAI__API_KEY", "")
    monkeypatch.setenv("LLM_GATEWAY__FALLBACK_PROVIDERS", "")

    settings = Settings(_env_file=None)

    assert settings.azure_openai.api_key is None
    assert settings.llm_gateway.fallback_providers == ()


def test_a2a_settings_have_one_audience_per_specialist(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("A2A__URLS", '{"refunds": "http://agent-refunds:8000"}')

    settings = Settings(_env_file=None).a2a

    assert settings.audience("refunds") == "api://genaipocs-agents/refunds"
    assert settings.audience("refunds") != settings.audience("creative")
    assert settings.urls == {"refunds": "http://agent-refunds:8000"}
    assert settings.allowed_callers == ["svc-orchestrator"]


def test_mcp_partner_is_off_by_default_and_points_to_the_local_simulator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    default = Settings(_env_file=None).mcp.partner
    assert not default.enabled
    assert default.client_secret.get_secret_value() == ""
    assert default.redirect_url == "http://127.0.0.1:8100/oauth/partner/callback"

    monkeypatch.setenv("MCP__PARTNER__ENABLED", "true")
    monkeypatch.setenv("MCP__PARTNER__PUBLIC_URL", "https://gw.genaipocs.example/")
    monkeypatch.setenv("MCP__PARTNER__CLIENT_SECRET", "s3cr3t")

    partner = Settings(_env_file=None).mcp.partner

    assert partner.enabled
    assert partner.redirect_url == "https://gw.genaipocs.example/oauth/partner/callback"
    assert "s3cr3t" not in repr(partner)  # SecretStr: no sale en logs.


def test_mcp_claim_that_is_the_customer_needs_no_identity_links() -> None:
    # Local, Cognito y GCP: el claim (`sub` o uno propio) ya es el cliente.
    assert McpSettings(auth="jwt", customer_claim="sub").identity_links == {}
    assert McpSettings(auth="jwt", customer_claim="customer_id").customer_claim == "customer_id"


def test_mcp_entra_oid_with_identity_links_starts() -> None:
    settings = McpSettings(auth="jwt", customer_claim="oid", identity_links={"oid-1": "cus_1"})
    assert settings.identity_links == {"oid-1": "cus_1"}


@pytest.mark.parametrize(
    "settings",
    [
        {"customer_claim": "oid"},
        {"gateway_auth": McpGatewayAuthSettings(customer_claim="oid")},
    ],
    ids=["servidor", "gateway"],
)
def test_mcp_entra_oid_without_identity_links_does_not_start(settings: dict[str, object]) -> None:
    # 14 B.7: con `oid` y sin vínculos, el servidor pedía los pedidos del oid (422 de la API).
    with pytest.raises(ValidationError, match="MCP__IDENTITY_LINKS"):
        McpSettings.model_validate({"auth": "jwt", **settings})


@pytest.mark.parametrize(
    "variable",
    ["MCP__ENTRA__CLIENT_SECRET", "MCP__PARTNER__CLIENT_SECRET"],
    ids=["entra", "partner"],
)
def test_startup_error_names_the_variable_and_hides_the_secrets(
    monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    # Pydantic imprime la entrada sin validar (antes de `SecretStr`) y el error va a los logs.
    monkeypatch.setenv("MCP__AUTH", "jwt")
    monkeypatch.setenv("MCP__CUSTOMER_CLAIM", "oid")
    monkeypatch.delenv("MCP__IDENTITY_LINKS", raising=False)
    monkeypatch.setenv(variable, "SECRETO-FALSO")
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)
    assert "MCP__IDENTITY_LINKS" in str(error.value)
    assert "SECRETO-FALSO" not in str(error.value)
    assert "input_value" not in str(error.value)


def test_mcp_entra_secret_and_federated_identity_are_exclusive() -> None:
    assert McpSettings().entra.managed_identity_client_id == ""
    with pytest.raises(ValidationError, match="excluyentes"):
        McpSettings.model_validate(
            {"entra": {"client_secret": "s", "managed_identity_client_id": "uami"}}
        )


def test_mcp_oid_without_jwt_is_not_checked() -> None:
    # Con `auth=none` el claim no se usa: identidad fija de desarrollo.
    assert McpSettings(customer_claim="oid").auth == "none"


def test_mcp_gateway_is_local_by_default_and_gcp_overrides_its_inbound_idp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    default = Settings(_env_file=None).mcp
    assert (default.exchanger, default.authorization_server) == ("dev", "")
    assert default.gateway_auth.require_scopes
    assert default.gateway_customer_claim == "sub"

    monkeypatch.setenv("MCP__EXCHANGER", "gcp")
    monkeypatch.setenv("MCP__SIGNER_SERVICE_ACCOUNT", "gw@genaipocs-dev.iam.gserviceaccount.com")
    monkeypatch.setenv("MCP__GATEWAY_AUTH__AUDIENCE", "genaipocs-dev")
    monkeypatch.setenv("MCP__GATEWAY_AUTH__CUSTOMER_CLAIM", "customer_id")
    monkeypatch.setenv("MCP__GATEWAY_AUTH__REQUIRE_SCOPES", "false")

    settings = Settings(_env_file=None).mcp

    assert settings.exchanger == "gcp"
    assert settings.gateway_auth.audience == "genaipocs-dev"
    assert not settings.gateway_auth.require_scopes
    # El claim del cliente solo cambia en la entrada del gateway; los servidores siguen con `sub`.
    assert (settings.gateway_customer_claim, settings.customer_claim) == ("customer_id", "sub")
    monkeypatch.setenv("MCP__EXCHANGE_TTL_S", str(13 * 3600))
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_managed_router_is_off_by_default_and_set_per_cloud(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "LLM_GATEWAY__ROUTER",
        "AZURE_OPENAI__ROUTER_DEPLOYMENT",
        "BEDROCK__PROMPT_ROUTER_ARN",
        "GEMINI__ROUTER_MODEL",
        "GEMINI__ROUTER_PREFERENCE",
    ):
        monkeypatch.delenv(name, raising=False)
    defaults = Settings(_env_file=None)
    assert defaults.llm_gateway.router == "heuristic"
    assert defaults.azure_openai.router_deployment == "model-router"
    assert defaults.bedrock.prompt_router_arn == ""
    assert defaults.gemini.router_preference == "BALANCED"

    monkeypatch.setenv("LLM_GATEWAY__ROUTER", "managed")
    monkeypatch.setenv(
        "BEDROCK__PROMPT_ROUTER_ARN",
        "arn:aws:bedrock:eu-west-1:1:default-prompt-router/amazon.nova:1",
    )
    monkeypatch.setenv("GEMINI__ROUTER_PREFERENCE", "PRIORITIZE_COST")

    settings = Settings(_env_file=None)
    assert settings.llm_gateway.router == "managed"
    assert settings.bedrock.prompt_router_arn.endswith("default-prompt-router/amazon.nova:1")
    assert settings.gemini.router_preference == "PRIORITIZE_COST"

    monkeypatch.setenv("GEMINI__ROUTER_PREFERENCE", "CHEAPEST")
    with pytest.raises(ValueError, match="router_preference"):
        Settings(_env_file=None)


def test_gateway_resilience_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    defaults = Settings(_env_file=None).llm_gateway
    assert defaults.max_queue_seconds == 10.0
    assert defaults.circuit_failure_threshold == 5

    monkeypatch.setenv("LLM_GATEWAY__MAX_CONCURRENCY", "4")
    monkeypatch.setenv("LLM_GATEWAY__CIRCUIT_RESET_SECONDS", "2.5")

    gateway = Settings(_env_file=None).llm_gateway
    assert gateway.max_concurrency == 4
    assert gateway.circuit_reset_seconds == 2.5


def test_telemetry_is_off_by_default_and_never_captures_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    defaults = Settings(_env_file=None).telemetry
    assert defaults.exporter == "none"
    assert defaults.capture_content is False
    assert defaults.otlp_endpoint == "http://127.0.0.1:4318"
    assert defaults.metrics_interval_seconds == 15.0

    monkeypatch.setenv("TELEMETRY__EXPORTER", "otlp")
    monkeypatch.setenv("TELEMETRY__SAMPLE_RATIO", "0.25")
    monkeypatch.setenv("TELEMETRY__LOG_FORMAT", "json")

    telemetry = Settings(_env_file=None).telemetry
    assert telemetry.exporter == "otlp"
    assert telemetry.sample_ratio == 0.25
    assert telemetry.log_format == "json"

    monkeypatch.setenv("TELEMETRY__SAMPLE_RATIO", "1.5")
    with pytest.raises(ValueError, match="sample_ratio"):
        Settings(_env_file=None)


def test_rate_limit_is_local_by_default_and_redis_is_its_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    defaults = Settings(_env_file=None)
    assert defaults.rate_limit.backend == "memory"
    assert defaults.scale_redis.port == 6380  # No es el Redis de Langfuse.

    monkeypatch.setenv("RATE_LIMIT__BACKEND", "redis")
    monkeypatch.setenv("RATE_LIMIT__PUBLIC_PER_MINUTE", "7")
    monkeypatch.setenv("SCALE_REDIS__PASSWORD", "secreto")

    settings = Settings(_env_file=None)
    assert settings.rate_limit.backend == "redis"
    assert settings.rate_limit.public_per_minute == 7
    assert "secreto" not in repr(settings.scale_redis)


def test_semantic_cache_threshold_is_calibrated_unless_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    defaults = Settings(_env_file=None).semantic_cache
    assert (defaults.enabled, defaults.backend, defaults.threshold) == (True, "memory", None)

    monkeypatch.setenv("SEMANTIC_CACHE__THRESHOLD", "0.87")
    monkeypatch.setenv("SEMANTIC_CACHE__INDEX_VERSION", "v2")

    settings = Settings(_env_file=None).semantic_cache
    assert (settings.threshold, settings.index_version) == (0.87, "v2")


def test_provider_chain_puts_fallback_after_primary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "azure")
    monkeypatch.setenv("LLM_GATEWAY__FALLBACK_PROVIDERS", "aws")

    assert Settings(_env_file=None).provider_chain() == [LLMProvider.AZURE, LLMProvider.AWS]


def test_provider_chain_spans_three_clouds_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """2.G2: una cadena, no un único respaldo. El principal o un repetido no se duplican."""
    monkeypatch.setenv("LLM_PROVIDER", "azure")
    monkeypatch.setenv("LLM_GATEWAY__FALLBACK_PROVIDERS", "aws, gcp,azure,aws")

    assert Settings(_env_file=None).provider_chain() == [
        LLMProvider.AZURE,
        LLMProvider.AWS,
        LLMProvider.GCP,
    ]


def test_unknown_fallback_provider_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_GATEWAY__FALLBACK_PROVIDERS", "aws,nube-x")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_gcp_is_a_provider_like_the_other_two(monkeypatch: pytest.MonkeyPatch) -> None:
    """La pasada GCP empieza por aquí: el enum y el fallback ya admiten la tercera nube."""
    monkeypatch.setenv("LLM_PROVIDER", "gcp")
    monkeypatch.setenv("LLM_GATEWAY__FALLBACK_PROVIDERS", "aws")
    monkeypatch.setenv("GCP__PROJECT", "genaipocs-dev")
    monkeypatch.setenv("GEMINI__CHEAP_CHAT_MODEL", "gemini-3.1-flash-lite")
    monkeypatch.setenv("GEMINI__THINKING_LEVEL", "medium")

    settings = Settings(_env_file=None)

    assert settings.provider_chain() == [LLMProvider.GCP, LLMProvider.AWS]
    assert (settings.gcp.project, settings.gcp.region) == ("genaipocs-dev", "europe-west4")
    gemini = settings.gemini
    assert gemini.cheap_chat_model == "gemini-3.1-flash-lite"
    assert (gemini.thinking_level, gemini.cheap_thinking_level) == ("medium", "low")
    # Agent Platform en la multirregión `eu` por defecto (S.6, residencia en la UE); la clave solo
    # para la Developer API.
    assert (gemini.enterprise, gemini.location, gemini.api_key) == (True, "eu", None)
    # El juez no puede ser el mismo modelo que genera (sesgo de autopreferencia).
    assert gemini.judge_model not in {gemini.chat_model, gemini.cheap_chat_model}


def test_gemini_cache_is_implicit_by_default_and_its_ttl_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert (
        Settings(_env_file=None).gemini.cache,
        Settings(_env_file=None).gemini.cache_ttl_seconds,
    ) == (
        "implicit",
        600,
    )

    monkeypatch.setenv("GEMINI__CACHE", "explicit")
    monkeypatch.setenv("GEMINI__CACHE_TTL_SECONDS", "30")  # Por debajo del mínimo de la API.

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_gemini_rejects_an_unknown_thinking_level(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI__THINKING_LEVEL", "xhigh")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_pubsub_falls_back_to_the_gcp_project(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GCP__PROJECT", "genaipocs-dev")

    assert Settings(_env_file=None).pubsub_project() == "genaipocs-dev"

    monkeypatch.setenv("PUBSUB__PROJECT", "genaipocs-messaging")

    assert Settings(_env_file=None).pubsub_project() == "genaipocs-messaging"


def test_pubsub_rejects_fewer_than_five_delivery_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pub/Sub no admite un dead-letter policy con menos de 5 entregas (contrato: 3 en el resto)."""
    monkeypatch.setenv("PUBSUB__MAX_DELIVERY_ATTEMPTS", "3")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_pubsub_max_lease(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings(_env_file=None).pubsub.max_lease_s == 3600

    monkeypatch.setenv("PUBSUB__MAX_LEASE_S", "0")
    assert Settings(_env_file=None).pubsub.max_lease_s == 0

    monkeypatch.setenv("PUBSUB__MAX_LEASE_S", "-1")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_scale_redis_auth_and_tls(monkeypatch: pytest.MonkeyPatch) -> None:
    defaults = Settings(_env_file=None).scale_redis
    assert (defaults.auth, defaults.tls, defaults.tls_ca_file) == ("password", False, "")
    # Sin hash tag: Valkey no lo admite en el PREFIX del índice (10.G2).
    assert Settings(_env_file=None).semantic_cache.key_prefix == "genaipocs-sc"

    monkeypatch.setenv("SCALE_REDIS__AUTH", "gcp_iam")
    monkeypatch.setenv("SCALE_REDIS__TLS", "true")
    monkeypatch.setenv("SCALE_REDIS__TLS_CA_FILE", "memorystore-server-ca.pem")
    memorystore = Settings(_env_file=None).scale_redis
    assert (memorystore.auth, memorystore.tls) == ("gcp_iam", True)
    assert memorystore.tls_ca_file == "memorystore-server-ca.pem"

    monkeypatch.setenv("SCALE_REDIS__AUTH", "entra")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_gemini_cache_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings(_env_file=None).gemini.cache_registry == "local"

    monkeypatch.setenv("GEMINI__CACHE_REGISTRY", "redis")
    assert Settings(_env_file=None).gemini.cache_registry == "redis"

    monkeypatch.setenv("GEMINI__CACHE_REGISTRY", "memcached")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_gcp_lane_b_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GCP_VECTOR_SEARCH__COLLECTION", "knowledge-v2")
    monkeypatch.setenv("GEMINI__EMBEDDING_BATCH_SIZE", "1")
    monkeypatch.setenv("GCP_FIRESTORE__COLLECTION", "knowledge-v3")

    settings = Settings(_env_file=None)

    assert settings.gcp_vector_search.collection == "knowledge-v2"
    assert settings.gcp_vector_search.location == ""  # = GCP__REGION
    # 15.3: Firestore, base `(default)` (la única con capa gratuita) por defecto.
    assert settings.gcp_firestore.database == "(default)"
    assert settings.gcp_firestore.collection == "knowledge-v3"
    assert settings.gemini.embedding_batch_size == 1

    monkeypatch.setenv("GEMINI__EMBEDDING_BATCH_SIZE", "251")  # La API admite 250 como mucho.
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_gcp_ranking_is_pinned_and_global(monkeypatch: pytest.MonkeyPatch) -> None:
    """4.G1: modelo fijado (no `@latest`) y configuración por defecto del proyecto."""
    ranking = Settings(_env_file=None).gcp_ranking
    assert (ranking.model, ranking.location, ranking.ranking_config) == (
        "semantic-ranker-default-004",
        "global",
        "default_ranking_config",
    )

    monkeypatch.setenv("GCP_RANKING__MODEL", "semantic-ranker-fast-004")
    assert Settings(_env_file=None).gcp_ranking.model == "semantic-ranker-fast-004"


def test_gcp_lane_a_has_one_corpus_per_acl(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GCP_RAG_ENGINE__PUBLIC_CORPUS", "projects/p/locations/l/ragCorpora/1")

    rag = Settings(_env_file=None).gcp_rag_engine

    assert rag.corpora() == {"public": "projects/p/locations/l/ragCorpora/1", "internal": ""}
    assert (rag.chunk_size, rag.chunk_overlap) == (300, 60)
    # 4.G2: sin modelo de generación ni reranker por defecto (solo `retrieve`, sin coste extra).
    assert (rag.generation_model, rag.generation_location, rag.rerank_model) == ("", "", "")


def test_gcp_agent_search_defaults_match_terraform() -> None:
    """4.G3: los nombres por defecto son los de `agent_search.tf` y la ubicación, multirregión."""
    search = Settings(_env_file=None).gcp_agent_search
    assert (search.location, search.data_store, search.engine) == (
        "eu",
        "knowledge",
        "knowledge-search",
    )
    assert (search.bucket, search.prefix, search.answer_model) == ("", "agent-search", "stable")


def test_bedrock_eval_needs_terraform_outputs_and_rejects_a_bad_threshold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """5.P: sin bucket ni rol no hay job; el evaluador no es el juez nativo (no lo admite)."""
    evals = Settings(_env_file=None).bedrock_eval
    assert (evals.region, evals.bucket, evals.role_arn, evals.prefix) == ("", "", "", "evals")
    assert evals.evaluator_model_id == "eu.anthropic.claude-sonnet-4-6"
    assert evals.evaluator_model_id != Settings(_env_file=None).bedrock.judge_model_id
    assert evals.faithfulness_pass == 1.0

    monkeypatch.setenv("BEDROCK_EVAL__FAITHFULNESS_PASS", "1.5")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_pii_detector_is_local_by_default_and_azure_language_needs_its_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """8.P1: Azure Language solo por configuración; sin clave, Entra ID."""
    for name in [n for n in os.environ if n.upper().startswith(("GUARDRAILS__", "AZURE_LANG"))]:
        monkeypatch.delenv(name)
    settings = Settings(_env_file=None)
    assert settings.guardrails.pii == "regex"
    language = settings.azure_language
    assert (language.endpoint, language.api_key) == ("", None)
    assert (language.min_score, language.timeout_seconds) == (0.8, 5.0)

    monkeypatch.setenv("GUARDRAILS__PII", "azure")
    monkeypatch.setenv("AZURE_LANGUAGE__ENDPOINT", "https://lang.cognitiveservices.azure.com")
    settings = Settings(_env_file=None)
    assert settings.guardrails.pii == "azure"
    assert settings.azure_language.endpoint.startswith("https://lang.")

    monkeypatch.setenv("AZURE_LANGUAGE__MIN_SCORE", "1.5")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_comprehend_is_regional_and_rejects_a_bad_threshold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """8.P2: Comprehend en la región de Bedrock por defecto y con el umbral de Azure Language."""
    for name in [n for n in os.environ if n.upper().startswith("COMPREHEND__")]:
        monkeypatch.delenv(name)
    comprehend = Settings(_env_file=None).comprehend
    assert (comprehend.region, comprehend.profile) == ("eu-north-1", None)
    assert (comprehend.min_score, comprehend.timeout_seconds) == (0.8, 5.0)

    monkeypatch.setenv("GUARDRAILS__PII", "aws")
    monkeypatch.setenv("COMPREHEND__REGION", "eu-central-1")
    settings = Settings(_env_file=None)
    assert (settings.guardrails.pii, settings.comprehend.region) == ("aws", "eu-central-1")

    monkeypatch.setenv("COMPREHEND__TIMEOUT_SECONDS", "0")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_gcp_agent_platform_is_local_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """7.G3: sin motores, memoria en el proceso y el sabor `agentplatform` con su emulador."""
    platform = Settings(_env_file=None).gcp_agent_platform
    assert (platform.memory_engine, platform.runtime_engine) == ("", "")

    engine = "projects/p/locations/europe-west4/reasoningEngines/1"
    monkeypatch.setenv("GCP_AGENT_PLATFORM__MEMORY_ENGINE", engine)
    assert Settings(_env_file=None).gcp_agent_platform.memory_engine == engine


def test_agent_memory_is_local_by_default_and_rejects_unknown_backends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """7.P1: la memoria gestionada solo se activa por configuración."""
    prefixes = ("AGENT_MEMORY__", "AGENTCORE__", "FOUNDRY_MEMORY__", "AZURE_OPENAI__")
    for name in [n for n in os.environ if n.upper().startswith(prefixes)]:
        monkeypatch.delenv(name)
    settings = Settings(_env_file=None)
    assert settings.agent_memory.backend == "memory"
    assert (settings.agentcore.memory_id, settings.agentcore.harness_arn) == ("", "")
    assert settings.foundry_memory.store == "genaipocs-preferences"
    # Los modelos del almacén son despliegues de foundry.tf (los mismos nombres por defecto).
    memory, azure = settings.foundry_memory, settings.azure_openai
    assert (memory.chat_model, memory.embedding_model) == (
        azure.cheap_chat_deployment,
        azure.embedding_deployment,
    )
    assert memory.ttl_days == 365

    monkeypatch.setenv("AGENT_MEMORY__BACKEND", "foundry")
    monkeypatch.setenv("AGENTCORE__MEMORY_ID", "mem-123")
    settings = Settings(_env_file=None)
    assert (settings.agent_memory.backend, settings.agentcore.memory_id) == ("foundry", "mem-123")

    monkeypatch.setenv("AGENT_MEMORY__BACKEND", "cosmos")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_managed_mlflow_is_off_by_default() -> None:
    """12.P3: sin el ARN de la MLflow App ni la URI del workspace, solo el MLflow local."""
    llmops = Settings(_env_file=None).llmops
    assert (llmops.sagemaker_mlflow_arn, llmops.azureml_mlflow_uri) == ("", "")


def test_documents_are_local_only_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in [k for k in os.environ if k.startswith("DOCUMENTS__")]:
        monkeypatch.delenv(key)
    default = Settings(_env_file=None).documents
    assert default.parser == "local"
    assert str(default.local_root) == os.path.join("data", "documents")
    assert (default.s3_bucket, default.blob_account_url, default.gcs_bucket) == ("", "", "")
    assert default.blob_connection_string is None

    monkeypatch.setenv("DOCUMENTS__BLOB_CONNECTION_STRING", "UseDevelopmentStorage=true")
    monkeypatch.setenv("DOCUMENTS__S3_BUCKET", "genaipocs-documents")

    documents = Settings(_env_file=None).documents

    assert documents.s3_bucket == "genaipocs-documents"
    assert "UseDevelopmentStorage" not in repr(documents)
