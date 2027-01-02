from __future__ import annotations

from decimal import Decimal

import pytest

from genaipocs_core.application.llm import (
    DEFAULT_EXCHANGE_RATE,
    DEFAULT_PRICES,
    ExchangeRate,
    ModelPrice,
    PriceTable,
    format_eur,
    normalize_model_name,
)
from genaipocs_core.application.llm.pricing import GEMINI_NON_GLOBAL_PRICES
from genaipocs_core.config import GeminiSettings, Settings
from genaipocs_core.ports import TokenUsage


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("bedrock/converse/eu.amazon.nova-lite-v1:0", "amazon.nova-lite-v1:0"),
        ("eu.anthropic.claude-haiku-4-5-20251001-v1:0", "anthropic.claude-haiku-4-5-20251001-v1:0"),
        ("azure/gpt-4.1-mini", "gpt-4.1-mini"),
        ("gpt-4.1-mini-2025-04-14", "gpt-4.1-mini-2025-04-14"),
    ],
)
def test_normalize_model_name(raw: str, expected: str) -> None:
    assert normalize_model_name(raw) == expected


def test_lookup_uses_longest_prefix() -> None:
    prices = PriceTable()

    assert prices.lookup("gpt-4.1-mini-2025-04-14") == prices.lookup("gpt-4.1-mini")
    assert prices.lookup("gpt-4.1-mini") != prices.lookup("gpt-4.1")
    assert prices.lookup("modelo-desconocido") is None


def test_cached_tokens_are_billed_at_discount() -> None:
    usage = TokenUsage(input_tokens=2000, output_tokens=10, cached_input_tokens=1536)

    # (464 x 0.40 + 1536 x 0.10 + 10 x 1.60) / 1M
    assert PriceTable().cost("gpt-4.1-mini-2025-04-14", usage) == Decimal("0.0003552")


def test_cache_writes_have_their_own_price() -> None:
    usage = TokenUsage(input_tokens=5000, output_tokens=100, cache_write_tokens=4800)

    # (200 x 1.00 + 4800 x 1.25 + 100 x 5.00) / 1M
    cost = PriceTable().cost("eu.anthropic.claude-haiku-4-5-20251001-v1:0", usage)

    assert cost == Decimal("0.0067")


def test_claude_5_5_on_bedrock_with_the_regional_eu_profile() -> None:
    usage = TokenUsage(input_tokens=5000, output_tokens=100, cached_input_tokens=2000)

    # Haiku 5.5: (3000 x 0.11 + 2000 x 0.011 + 100 x 0.55) / 1M
    assert PriceTable().cost("eu.anthropic.claude-haiku-5-5", usage) == Decimal("0.000407")
    # Sonnet 5.5: (3000 x 2.20 + 2000 x 0.11 + 100 x 11.00) / 1M
    assert PriceTable().cost("eu.anthropic.claude-sonnet-5-5", usage) == Decimal("0.00792")


def test_aws_models_of_the_free_plan() -> None:
    usage = TokenUsage(input_tokens=5000, output_tokens=100, cached_input_tokens=2000)

    # Nova 2 Lite: (3000 x 0.363 + 2000 x 0.09075 + 100 x 2.992) / 1M
    assert PriceTable().cost("eu.amazon.nova-2-lite-v1:0", usage) == Decimal("0.0015697")
    # gpt-oss-120b, sin caché: (5000 x 0.15 + 100 x 0.60) / 1M
    assert PriceTable().cost("openai.gpt-oss-120b-1:0", usage) == Decimal("0.00081")
    # Nova 2 Lite no se confunde con Nova Lite (prefijo más largo).
    table = PriceTable()
    assert table.lookup("eu.amazon.nova-2-lite-v1:0") != table.lookup("eu.amazon.nova-lite-v1:0")


def test_gemini_implicit_cache_and_thinking_tokens() -> None:
    # 4096 cacheados (dentro de la entrada) y 38 de salida, de ellos 30 de razonamiento.
    usage = TokenUsage(input_tokens=5000, output_tokens=38, cached_input_tokens=4096)

    # (904 x 1.50 + 4096 x 0.075 + 38 x 7.50) / 1M
    assert PriceTable().cost("gemini-4-hydrogen", usage) == Decimal("0.0019482")
    # LiteLLM (2.G2) antepone la ruta; el prefijo más largo separa Flash-Lite de Flash.
    lite = PriceTable().lookup("vertex_ai/gemini-3.5-flash-lite")
    assert lite is not None
    assert lite.input == Decimal("0.30")


def test_gemini_explicit_cache_bills_write_read_and_storage() -> None:
    # Petición que crea la caché: 4500 escritos (precio de entrada) que además se leen (90 % de
    # descuento) y 20 sin cachear; el adaptador suma la escritura a la entrada (9020).
    usage = TokenUsage(9020, 5, cached_input_tokens=4500, cache_write_tokens=4500)
    prices = PriceTable()

    # (20 x 0.30 + 4500 x 0.03 + 4500 x 0.30 + 5 x 2.50) / 1M
    assert prices.cost("gemini-3.5-flash-lite", usage) == Decimal("0.0015035")
    # El almacenamiento va aparte: 4500 tokens durante 30 minutos a 1 $ por millón y hora.
    assert prices.storage_cost("gemini-3.5-flash-lite", 4500, 1800) == Decimal("0.00225")
    # Gemini 4 no tiene caché explícita.
    assert prices.storage_cost("gemini-4-hydrogen", 4500, 1800) is None


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        # (904 x entrada + 4096 x cacheada + 38 x salida) / 1M, con la columna «Non-global».
        ("gemini-4-hydrogen", "0.00214302"),
        ("gemini-4-argon", "0.00571472"),
        ("gemini-3.8-flash", "0.00248094"),
        ("vertex_ai/gemini-3.5-flash-lite", "0.000537988"),
    ],
)
def test_gemini_outside_global_has_its_own_price(model: str, expected: str) -> None:
    usage = TokenUsage(input_tokens=5000, output_tokens=38, cached_input_tokens=4096)
    eu = PriceTable(gemini_location="eu").cost(model, usage)
    world = PriceTable(gemini_location="global").cost(model, usage)

    assert eu == Decimal(expected)
    assert world is not None and world < eu
    assert PriceTable().cost(model, usage) == world


@pytest.mark.parametrize("location", ["europe-west4", "us", "", "globall"])
def test_only_global_gets_the_global_price(location: str) -> None:
    eu = PriceTable(gemini_location="eu")
    other = PriceTable(gemini_location=location)

    assert other.lookup("gemini-4-hydrogen") == eu.lookup("gemini-4-hydrogen")
    # La ubicación de Gemini no toca a los demás proveedores.
    assert other.lookup("gpt-4.1-mini") == PriceTable().lookup("gpt-4.1-mini")


def test_gemini_without_a_published_price_outside_global_is_unknown() -> None:
    new = {"gemini-9-nuevo": DEFAULT_PRICES["gemini-4-hydrogen"]}

    assert PriceTable(new).lookup("gemini-9-nuevo") is not None
    assert PriceTable(new, gemini_location="eu").cost("gemini-9-nuevo", TokenUsage(10, 10)) is None
    # El almacenamiento de la caché explícita tampoco está publicado: desconocido, no cero.
    eu = PriceTable(gemini_location="eu")
    assert eu.storage_cost("gemini-3.5-flash-lite", 4500, 1800) is None


def test_every_gemini_has_a_price_outside_global() -> None:
    gemini = {name for name in DEFAULT_PRICES if name.startswith("gemini-")}

    assert gemini == set(GEMINI_NON_GLOBAL_PRICES)


def test_settings_price_gemini_where_it_is_served() -> None:
    def price(**gemini: object) -> ModelPrice | None:
        settings = Settings(_env_file=None, gemini=GeminiSettings.model_validate(gemini))
        return settings.price_table().lookup("gemini-4-hydrogen")

    assert price() == GEMINI_NON_GLOBAL_PRICES["gemini-4-hydrogen"]  # `eu` por defecto
    assert price(location="global") == DEFAULT_PRICES["gemini-4-hydrogen"]
    # La Developer API no tiene ubicación.
    assert price(enterprise=False) == DEFAULT_PRICES["gemini-4-hydrogen"]


def test_unknown_model_has_no_cost() -> None:
    assert PriceTable().cost("modelo-desconocido", TokenUsage(10, 10)) is None


def test_gpt5_azure_models_have_prices() -> None:
    # 14 A.2: el nombre que devuelve Azure lleva la versión (`gpt-5.6-luna-2026-07-09`).
    table = PriceTable()
    luna = table.lookup("gpt-5.6-luna-2026-07-09")
    assert luna is not None and luna.cache_write == Decimal("0.25")
    assert table.lookup("gpt-5.6-terra") is not None
    assert table.lookup("gpt-5-mini-2025-08-07") is not None


def test_exchange_rate_converts_and_describes_itself() -> None:
    rate = ExchangeRate(Decimal("0.91"), "2026-12-08")

    assert rate.to_eur(Decimal(1)) == Decimal("0.91")
    assert rate.to_usd(Decimal("0.91")) == Decimal(1)
    assert rate.describe() == "1 $ = 0,91 € (lista de precios de Azure, 2026-12-08)"
    assert format_eur(Decimal("0.1")) == "0.100000 €"
    assert rate == DEFAULT_EXCHANGE_RATE


def test_the_rate_comes_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COSTS__EUR_PER_USD", "0.95")
    monkeypatch.setenv("COSTS__RATE_DATE", "2027-01-01")

    rate = Settings(_env_file=None).costs.exchange_rate()

    assert rate == ExchangeRate(Decimal("0.95"), "2027-01-01")
