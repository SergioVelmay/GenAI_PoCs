"""Contabilidad de coste por petición a partir de los tokens que devuelve cada proveedor."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from genaipocs_core.ports import TokenUsage

_PER_MILLION = Decimal(1_000_000)
_REGION_PREFIXES = frozenset({"eu", "us", "apac", "global", "jp", "au", "ca", "us-gov"})


@dataclass(frozen=True, slots=True)
class ModelPrice:
    """USD por millón de tokens. `cache_write=None` => la escritura en caché cuesta como `input`.

    `cache_storage_per_hour`: USD por millón de tokens y hora de una caché explícita (Gemini
    `CachedContent`); None = el modelo no la tiene o no se cobra aparte.
    """

    input: Decimal
    output: Decimal
    cached_input: Decimal
    cache_write: Decimal | None = None
    cache_storage_per_hour: Decimal | None = None


def _p(
    inp: str, out: str, cached: str, write: str | None = None, *, storage: str | None = None
) -> ModelPrice:
    return ModelPrice(
        Decimal(inp),
        Decimal(out),
        Decimal(cached),
        None if write is None else Decimal(write),
        None if storage is None else Decimal(storage),
    )


# Precios orientativos on-demand (Global Standard en Azure, US en Bedrock). Revísalos en la
# página oficial antes de sacar conclusiones: cambian y varían por región.
DEFAULT_PRICES: Mapping[str, ModelPrice] = {
    "gpt-4.1-nano": _p("0.10", "0.40", "0.025"),
    "gpt-4.1-mini": _p("0.40", "1.60", "0.10"),
    "gpt-4.1": _p("2.00", "8.00", "0.50"),
    "gpt-4o-mini": _p("0.15", "0.60", "0.075"),
    # GPT-5 en Azure (14 A.2, API de precios de Azure del 08-12-2026, Global Standard; Data Zone
    # ~+10 %). Los `gpt-5.6` cobran la escritura en caché (1,25 veces la entrada) y tienen tarifa de
    # contexto largo aparte (el doble): aquí, la de contexto corto.
    "gpt-5-mini": _p("0.45", "3.60", "0.045"),
    "gpt-5.6-luna": _p("0.20", "1.20", "0.02", "0.25"),
    "gpt-5.6-terra": _p("2.00", "12.00", "0.20", "2.50"),
    "gpt-5.6-sol": _p("4.00", "20.00", "0.40", "5.00"),
    "amazon.nova-micro": _p("0.035", "0.14", "0.00875"),
    "amazon.nova-lite": _p("0.06", "0.24", "0.015"),
    "amazon.nova-pro": _p("0.80", "3.20", "0.20"),
    # Modelos de AWS de la 13.4 (Price List API de AWS del 26-12-2026, `eu-north-1`): Nova 2 Lite
    # con el perfil `eu.` (la escritura en caché es gratis) y gpt-oss-120b bajo demanda en la
    # región, sin caché (la "cacheada" vale lo mismo que la entrada).
    "amazon.nova-2-lite": _p("0.363", "2.992", "0.09075", "0"),
    "openai.gpt-oss-120b": _p("0.15", "0.60", "0.15"),
    "anthropic.claude-haiku-4-5": _p("1.00", "5.00", "0.10", "1.25"),
    "anthropic.claude-sonnet-4-5": _p("3.00", "15.00", "0.30", "3.75"),
    # Claude 5.5 en Bedrock (13.4, Price List API de AWS del 26-12-2026, `eu-north-1`, perfil `eu.`
    # regional; el `global.` es ~10 % más barato). Escritura en caché de 5 min; hasta 100 K tokens
    # de entrada en Haiku (por encima, tarifa de contexto largo, 5 veces la entrada).
    "anthropic.claude-haiku-5-5": _p("0.11", "0.55", "0.011", "0.1375"),
    "anthropic.claude-sonnet-5-5": _p("2.20", "11.00", "0.11", "2.75"),
    # Gemini (endpoint `global`; las demás ubicaciones, en `GEMINI_NON_GLOBAL_PRICES`), verificado
    # el 14-11-2026 y, salvo el almacenamiento, el 02-01-2027. La caché implícita no cobra
    # escritura (la página anuncia precio de escritura en Gemini 4 desde el 12-01-2027).
    # Con las subidas ya en vigor: Argon (antes, 2/10) desde el 1-12-2026 y 3.8 Flash (antes,
    # 0,75/3,75) desde el 1-1-2027.
    # La explícita (2.G3) cobra la creación como entrada y el almacenamiento por hora; Gemini 4
    # no la admite (sin `storage`).
    "gemini-4-hydrogen": _p("1.50", "7.50", "0.075"),
    "gemini-4-argon": _p("4.00", "20.00", "0.20"),
    "gemini-3.8-flash": _p("1.50", "7.50", "0.15", storage="1.00"),
    "gemini-3.5-flash-lite": _p("0.30", "2.50", "0.03", storage="1.00"),
}

GEMINI_GLOBAL_LOCATION = "global"

# Gemini fuera del endpoint `global` (`eu`, `us` o una región): columna «Non-global», nivel
# Standard, de https://cloud.google.com/vertex-ai/generative-ai/pricing, leída modelo a modelo
# el 02-01-2027. La página no publica ahí el almacenamiento de la caché explícita: sin `storage`,
# su coste es desconocido (None), no el de `global`.
GEMINI_NON_GLOBAL_PRICES: Mapping[str, ModelPrice] = {
    "gemini-4-hydrogen": _p("1.65", "8.25", "0.0825"),
    "gemini-4-argon": _p("4.40", "22.00", "0.22"),
    "gemini-3.8-flash": _p("1.65", "8.25", "0.165"),
    "gemini-3.5-flash-lite": _p("0.33", "2.75", "0.033"),
}


def _prices_for(
    prices: Mapping[str, ModelPrice], gemini_location: str
) -> dict[str, ModelPrice | None]:
    """Los precios con Gemini en su ubicación. Solo `global` usa los precios globales; cualquier
    otro valor, también uno vacío o mal escrito, usa los de fuera de `global`, que son más caros.
    Un Gemini sin precio publicado ahí queda en None (coste desconocido), nunca con el global."""
    if gemini_location.strip().lower() == GEMINI_GLOBAL_LOCATION:
        return dict(prices)
    return {
        name: GEMINI_NON_GLOBAL_PRICES.get(name) if name.startswith("gemini-") else price
        for name, price in prices.items()
    }


@dataclass(frozen=True, slots=True)
class RouterPrice:
    """Tarifa de un router gestionado (2.P), que se suma a la del modelo que elige.

    Azure cobra por millón de tokens de entrada; Bedrock, por petición. Así, con turnos cortos,
    la tarifa de Bedrock puede costar más que el propio modelo barato.
    """

    per_million_input: Decimal = Decimal(0)
    per_request: Decimal = Decimal(0)


# Verificado el 28-11-2026. Azure: `model-router` 2025-11-18 en Data Zone Standard (0,14 en Global
# Standard). Bedrock: Intelligent Prompt Routing, 1 $ por 1000 peticiones (página de precios).
# GCP (Model Optimizer, experimental) no publica tarifa propia: solo el modelo elegido.
DEFAULT_ROUTER_PRICES: Mapping[str, RouterPrice] = {
    "azure-model-router": RouterPrice(per_million_input=Decimal("0.154")),
    "bedrock-prompt-router": RouterPrice(per_request=Decimal("0.001")),
    "gemini-model-optimizer": RouterPrice(),
}


@dataclass(frozen=True, slots=True)
class ExchangeRate:
    """USD -> EUR (14 A.4). Los proveedores publican los precios en dólares y la contabilidad
    interna (`PriceTable`, `LLMTracer.finish(cost_usd=...)`) los conserva; todo lo que se
    **muestra** o se usa como **tope** (informes, presupuestos, métricas, alertas) va en euros con
    este tipo.

    Un tipo fijo y fechado, no uno en vivo: los informes son reproducibles y se comparan entre sí.
    """

    eur_per_usd: Decimal
    date: str
    source: str = "lista de precios de Azure"

    def to_eur(self, usd: Decimal) -> Decimal:
        return usd * self.eur_per_usd

    def to_usd(self, eur: Decimal) -> Decimal:
        return eur / self.eur_per_usd

    def describe(self) -> str:
        """Cabecera de informe: `1 $ = 0,91 € (lista de precios de Azure, 2026-12-08)`."""
        rate = f"{self.eur_per_usd.normalize():f}".replace(".", ",")
        return f"1 $ = {rate} € ({self.source}, {self.date})"


# Cociente de los precios en euros y en dólares de la API de precios de Azure (mismo medidor) el
# 08-12-2026. Se cambia en `COSTS__EUR_PER_USD` y `COSTS__RATE_DATE`.
DEFAULT_EXCHANGE_RATE = ExchangeRate(Decimal("0.91"), "2026-12-08")


def format_eur(eur: Decimal, places: int = 6) -> str:
    """`0.123456 €`: el mismo número de decimales en todos los informes."""
    return f"{eur.quantize(Decimal(1).scaleb(-places))} €"


def normalize_model_name(model: str) -> str:
    """`bedrock/converse/eu.amazon.nova-lite-v1:0` -> `amazon.nova-lite-v1:0`."""
    name = model.lower().rsplit("/", 1)[-1]
    region, _, rest = name.partition(".")
    return rest if rest and region in _REGION_PREFIXES else name


class PriceTable:
    """Precios por modelo. El de Gemini depende de dónde se sirve: con ajustes a mano, usar
    `Settings.price_table()`, que pasa `GEMINI__LOCATION`."""

    def __init__(
        self,
        prices: Mapping[str, ModelPrice] = DEFAULT_PRICES,
        router_prices: Mapping[str, RouterPrice] = DEFAULT_ROUTER_PRICES,
        *,
        gemini_location: str = GEMINI_GLOBAL_LOCATION,
    ) -> None:
        self._prices = _prices_for(prices, gemini_location)
        self._router_prices = dict(router_prices)

    def lookup(self, model: str) -> ModelPrice | None:
        """Coincidencia por prefijo más largo: `gpt-4.1-mini-2025-04-14` -> `gpt-4.1-mini`."""
        name = normalize_model_name(model)
        matches = [key for key in self._prices if name.startswith(key)]
        return self._prices[max(matches, key=len)] if matches else None

    def cost(self, model: str, usage: TokenUsage) -> Decimal | None:
        price = self.lookup(model)
        if price is None:
            return None
        uncached = max(usage.input_tokens - usage.cached_input_tokens - usage.cache_write_tokens, 0)
        write_price = price.input if price.cache_write is None else price.cache_write
        total = (
            uncached * price.input
            + usage.cached_input_tokens * price.cached_input
            + usage.cache_write_tokens * write_price
            + usage.output_tokens * price.output
        )
        return total / _PER_MILLION

    def routed_cost(self, router: str, model: str, usage: TokenUsage) -> Decimal | None:
        """Coste de una petición servida por un router gestionado: el del modelo elegido más la
        tarifa del router. None si no se conoce el precio de alguno de los dos."""
        model_cost = self.cost(model, usage)
        fee = self._router_prices.get(router)
        if model_cost is None or fee is None:
            return None
        routing = fee.per_request + usage.input_tokens * fee.per_million_input / _PER_MILLION
        return model_cost + routing

    def storage_cost(self, model: str, tokens: int, seconds: float) -> Decimal | None:
        """Almacenamiento de una caché explícita: no depende de las peticiones, sino del tiempo
        que vive. Por eso no entra en `cost()` y se suma aparte (p. ej., en el benchmark)."""
        price = self.lookup(model)
        if price is None or price.cache_storage_per_hour is None:
            return None
        hours = Decimal(str(seconds)) / Decimal(3600)
        return tokens * price.cache_storage_per_hour * hours / _PER_MILLION
