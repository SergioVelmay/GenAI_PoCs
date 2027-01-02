"""Raíz de composición del gateway: decide qué adaptadores y capas se montan según `Settings`."""

from __future__ import annotations

from genaipocs_core.application.llm import (
    CircuitBreakerLLM,
    ConcurrencyLimitedLLM,
    FallbackLLM,
    HeuristicClassifier,
    LLMClassifier,
    ManagedRoutingLLM,
    ModelTier,
    NullTracer,
    ObservedLLM,
    PriceTable,
    RateLimitedLLM,
    RoutingLLM,
    SharedQuotaLLM,
)
from genaipocs_core.application.telemetry import TelemetryLLMTracer
from genaipocs_core.config import LLMProvider, Settings
from genaipocs_core.ports import LLMError, LLMPort, LLMTracer, RateLimiterPort


def build_provider_llm(settings: Settings, provider: LLMProvider, tier: ModelTier) -> LLMPort:
    """Un modelo concreto de un proveedor, sin capas (carril B: SDK nativo)."""
    if provider is LLMProvider.SIMULATED:
        from genaipocs_core.adapters.simulated_llm import SimulatedLLM

        # Una cuota por "despliegue" (nivel), compartida entre réplicas si hay Redis.
        return SimulatedLLM(settings.simulated_llm, quota=shared_limiter(settings), key=tier)
    if provider is LLMProvider.AZURE:
        from genaipocs_core.adapters.azure_openai import AzureOpenAILLM

        azure = settings.azure_openai
        cheap = tier is ModelTier.CHEAP
        return AzureOpenAILLM.from_settings(
            azure,
            deployment=azure.cheap_chat_deployment if cheap else azure.chat_deployment,
            reasoning_effort=azure.cheap_reasoning_effort if cheap else azure.reasoning_effort,
        )
    if provider is LLMProvider.GCP:
        from genaipocs_core.adapters.gemini import GeminiLLM

        gemini = settings.gemini
        cheap = tier is ModelTier.CHEAP
        return GeminiLLM.from_settings(
            settings.gcp,
            gemini,
            model=gemini.cheap_chat_model if cheap else gemini.chat_model,
            thinking_level=gemini.cheap_thinking_level if cheap else gemini.thinking_level,
            scale_redis=settings.scale_redis,
        )

    from genaipocs_core.adapters.bedrock import BedrockConverseLLM

    bedrock = settings.bedrock
    model_id = bedrock.cheap_chat_model_id if tier is ModelTier.CHEAP else bedrock.chat_model_id
    return BedrockConverseLLM.from_settings(bedrock, model_id=model_id)


# Tarifa de cada router gestionado en `PriceTable` (se suma a la del modelo elegido).
_ROUTER_PRICES = {
    LLMProvider.AZURE: "azure-model-router",
    LLMProvider.AWS: "bedrock-prompt-router",
    LLMProvider.GCP: "gemini-model-optimizer",
}


def build_managed_router_llm(settings: Settings, provider: LLMProvider) -> LLMPort:
    """El router gestionado de un proveedor (2.P, carril A), sin capas.

    Desde el gateway es un "modelo" más: la diferencia es que la respuesta dice qué modelo
    eligió (`LLMResponse.model`), y con eso se calcula el coste.
    """
    if provider is LLMProvider.SIMULATED:
        from genaipocs_core.adapters.simulated_llm import SimulatedLLM

        return SimulatedLLM(settings.simulated_llm, quota=shared_limiter(settings), key="router")
    if provider is LLMProvider.AZURE:
        from genaipocs_core.adapters.azure_openai import AzureOpenAILLM

        azure = settings.azure_openai
        return AzureOpenAILLM.from_settings(azure, deployment=azure.router_deployment)
    if provider is LLMProvider.GCP:
        from genaipocs_core.adapters.gemini import GeminiLLM

        return GeminiLLM.router_from_settings(settings.gcp, settings.gemini)
    if provider is not LLMProvider.AWS:
        raise LLMError(f"El proveedor '{provider}' no tiene router gestionado.")
    arn = settings.bedrock.prompt_router_arn
    if not arn:
        raise LLMError(
            "Falta BEDROCK__PROMPT_ROUTER_ARN (`aws bedrock list-prompt-routers`) para "
            "LLM_GATEWAY__ROUTER=managed con AWS."
        )
    from genaipocs_core.adapters.bedrock import BedrockConverseLLM

    return BedrockConverseLLM.from_settings(settings.bedrock, model_id=arn)


def build_tracer(settings: Settings) -> LLMTracer:
    """OpenTelemetry si está activo (fase 11); si no, el SDK de Langfuse si hay claves; si no,
    no se traza.

    Con OTel no se usa también el SDK de Langfuse: el collector ya le reenvía los spans y cada
    llamada saldría dos veces.
    """
    if settings.telemetry.exporter != "none":
        return TelemetryLLMTracer()
    if settings.langfuse.public_key and settings.langfuse.secret_key.get_secret_value():
        from genaipocs_core.adapters.langfuse_tracer import LangfuseTracer

        return LangfuseTracer.from_settings(settings.langfuse)
    return NullTracer()


def _resilient(
    settings: Settings,
    llm: LLMPort,
    *,
    tracer: LLMTracer,
    prices: PriceTable,
    name: str,
    metadata: dict[str, str],
    limiter: RateLimiterPort | None,
    router: str | None = None,
) -> LLMPort:
    """Un despliegue con su pila de resiliencia (fase 10.1).

    Breaker fuera: con el circuito abierto no se gasta cuota ni hueco. Bulkhead antes de la
    cuota: acota también a quien espera fichas. Rate limit dentro: lo más cerca del proveedor.
    Con `limiter` (Redis), la cuota RPM/TPM es la del despliegue, no la de cada réplica.
    """
    gateway = settings.llm_gateway
    quota: LLMPort = RateLimitedLLM(
        llm,
        requests_per_minute=gateway.requests_per_minute,
        tokens_per_minute=gateway.tokens_per_minute,
        max_wait=gateway.max_queue_seconds,
        name=name,
    )
    if limiter is not None:
        # Cuota del despliegue compartida entre réplicas; la local queda como red si Redis cae.
        quota = SharedQuotaLLM(
            quota,
            limiter,
            key=name,
            requests_per_minute=gateway.requests_per_minute,
            tokens_per_minute=gateway.tokens_per_minute,
            max_wait=gateway.max_queue_seconds,
        )
    return CircuitBreakerLLM(
        ConcurrencyLimitedLLM(
            ObservedLLM(
                quota,
                tracer=tracer,
                prices=prices,
                name=name,
                metadata=metadata,
                router=router,
            ),
            max_concurrency=gateway.max_concurrency,
            max_wait=gateway.max_queue_seconds,
            name=name,
        ),
        name=name,
        failure_threshold=gateway.circuit_failure_threshold,
        reset_timeout=gateway.circuit_reset_seconds,
    )


def _fallback(settings: Settings, candidates: list[LLMPort]) -> LLMPort:
    gateway = settings.llm_gateway
    return FallbackLLM(
        candidates,
        max_retries=gateway.max_retries,
        max_retry_after=gateway.max_retry_after_seconds,
    )


def _native_tier(
    settings: Settings,
    tier: ModelTier,
    tracer: LLMTracer,
    prices: PriceTable,
    limiter: RateLimiterPort | None,
) -> LLMPort:
    return _fallback(
        settings,
        [
            _resilient(
                settings,
                build_provider_llm(settings, provider, tier),
                tracer=tracer,
                prices=prices,
                name=f"{provider}:{tier}",
                metadata={"engine": "native", "provider": provider, "tier": tier},
                limiter=limiter,
            )
            for provider in settings.provider_chain()
        ],
    )


def _managed_route(
    settings: Settings,
    tracer: LLMTracer,
    prices: PriceTable,
    limiter: RateLimiterPort | None,
) -> LLMPort:
    """El router gestionado de cada nube de la cadena, con su pila de resiliencia: si el de una
    nube falla, el fallback salta al de la siguiente, igual que con los modelos."""
    return _fallback(
        settings,
        [
            _resilient(
                settings,
                build_managed_router_llm(settings, provider),
                tracer=tracer,
                prices=prices,
                name=f"{provider}:router",
                metadata={"engine": "native", "provider": provider, "tier": "router"},
                limiter=limiter,
                router=_ROUTER_PRICES.get(provider),
            )
            for provider in settings.provider_chain()
        ],
    )


def _litellm_routes(
    settings: Settings, tracer: LLMTracer, prices: PriceTable
) -> dict[ModelTier, LLMPort]:
    from genaipocs_core.adapters.litellm_gateway import LiteLLMGateway, build_router, model_group

    router = build_router(settings)
    return {
        tier: ObservedLLM(
            LiteLLMGateway(router, model_group(settings.llm_provider, tier)),
            tracer=tracer,
            prices=prices,
            name=f"litellm:{tier}",
            metadata={"engine": "litellm", "tier": tier},
        )
        for tier in ModelTier
    }


def judge_models(settings: Settings, provider: LLMProvider) -> tuple[str, frozenset[str]]:
    """El modelo juez de un proveedor y los modelos de su router (barato y potente)."""
    if provider is LLMProvider.AZURE:
        azure = settings.azure_openai
        return azure.judge_deployment, frozenset(
            {azure.chat_deployment, azure.cheap_chat_deployment}
        )
    if provider is LLMProvider.AWS:
        bedrock = settings.bedrock
        return bedrock.judge_model_id, frozenset(
            {bedrock.chat_model_id, bedrock.cheap_chat_model_id}
        )
    if provider is LLMProvider.GCP:
        gemini = settings.gemini
        return gemini.judge_model, frozenset({gemini.chat_model, gemini.cheap_chat_model})
    # Sin este corte, un valor nuevo del enum (o `simulated`) construiría Bedrock en silencio.
    raise LLMError(f"El proveedor '{provider}' no tiene modelo juez. Usa azure, aws o gcp.")


def build_judge_provider_llm(settings: Settings, provider: LLMProvider) -> LLMPort:
    """Modelo juez de evals de un proveedor (sin capas).

    Nunca uno de los modelos del router: el juez puntuaría sus propias respuestas (sesgo de
    autopreferencia). Se comprueba aquí, no solo en los valores por defecto, porque una variable
    de entorno puede romperlo sin que nada más falle.
    """
    judge, router = judge_models(settings, provider)
    if judge in router:
        raise LLMError(
            f"El juez de '{provider}' ({judge}) es también un modelo del router: "
            "elige otro modelo para juzgar"
        )
    if provider is LLMProvider.AZURE:
        from genaipocs_core.adapters.azure_openai import AzureOpenAILLM

        return AzureOpenAILLM.from_settings(
            settings.azure_openai,
            deployment=judge,
            reasoning_effort=settings.azure_openai.judge_reasoning_effort,
        )
    if provider is LLMProvider.GCP:
        from genaipocs_core.adapters.gemini import GeminiLLM

        gemini = settings.gemini
        return GeminiLLM.from_settings(
            settings.gcp,
            gemini,
            model=judge,
            thinking_level=gemini.judge_thinking_level,
            scale_redis=settings.scale_redis,
        )

    from genaipocs_core.adapters.bedrock import BedrockConverseLLM

    return BedrockConverseLLM.from_settings(settings.bedrock, model_id=judge)


def shared_limiter(
    settings: Settings, limiter: RateLimiterPort | None = None
) -> RateLimiterPort | None:
    """El limitador compartido: el que se inyecta o, con `RATE_LIMIT__BACKEND=redis`, Redis."""
    if limiter is not None or settings.rate_limit.backend != "redis":
        return limiter
    from genaipocs_core.adapters.redis_rate_limit import RedisRateLimiter

    return RedisRateLimiter.from_settings(
        settings.scale_redis, key_prefix=settings.rate_limit.key_prefix, gcp=settings.gcp
    )


def build_judge_llm(
    settings: Settings,
    *,
    tracer: LLMTracer | None = None,
    limiter: RateLimiterPort | None = None,
) -> LLMPort:
    """Juez fijo, fuera del router: si lo enrutara, juzgaría el mismo modelo que genera."""
    tracer = tracer or build_tracer(settings)
    prices = settings.price_table()
    return _fallback(
        settings,
        [
            _resilient(
                settings,
                build_judge_provider_llm(settings, provider),
                tracer=tracer,
                prices=prices,
                name=f"{provider}:judge",
                metadata={"engine": "native", "provider": provider, "tier": "judge"},
                limiter=shared_limiter(settings, limiter),
            )
            for provider in settings.provider_chain()
        ],
    )


def build_gateway(
    settings: Settings,
    *,
    tracer: LLMTracer | None = None,
    limiter: RateLimiterPort | None = None,
) -> LLMPort:
    """Gateway completo: routing barato/potente + fallback + breaker + bulkhead + rate limit +
    trazas y coste. Con `litellm`, los cooldowns y el rate limit son los del Router de LiteLLM.
    Con `router=managed` (2.P), el router gestionado de cada nube sustituye al clasificador y
    al modelo barato; el potente propio sigue atendiendo los turnos con tools de escritura."""
    tracer = tracer or build_tracer(settings)
    prices = settings.price_table()
    if settings.llm_gateway.router == "managed":
        if settings.llm_gateway.engine == "litellm":
            raise LLMError(
                "LLM_GATEWAY__ROUTER=managed solo con LLM_GATEWAY__ENGINE=native: el router "
                "gestionado es el carril A y LiteLLM, el C."
            )
        shared = shared_limiter(settings, limiter)
        return ManagedRoutingLLM(
            _managed_route(settings, tracer, prices, shared),
            _native_tier(settings, ModelTier.STRONG, tracer, prices, shared),
        )
    routes: dict[ModelTier, LLMPort]
    if settings.llm_gateway.engine == "litellm":
        routes = _litellm_routes(settings, tracer, prices)
    else:
        shared = shared_limiter(settings, limiter)
        routes = {tier: _native_tier(settings, tier, tracer, prices, shared) for tier in ModelTier}
    classifier = (
        LLMClassifier(routes[ModelTier.CHEAP])
        if settings.llm_gateway.router == "llm"
        else HeuristicClassifier()
    )
    return RoutingLLM(routes, classifier)
