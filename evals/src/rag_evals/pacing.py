"""Ritmo de las llamadas al modelo en las evals con coste (`--requests-per-minute`).

Una cuota baja (20 peticiones por minuto a Nova 2 Lite en la cuenta de AWS) se agota con unos
pocos casos a la vez, y la eval mide la cuota en lugar del modelo. Espaciar los casos no basta:
cada uno hace varias llamadas.

El freno es el limitador que admite `build_gateway`. Queda por debajo del fallback y de sus
reintentos, así que un reintento también espera su turno.
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable, Sequence

from genaipocs_core.config import Settings
from genaipocs_core.ports import RateLimitDecision, RateLimitRequest


class EvenRateLimiter:
    """Una llamada cada `60 / N` segundos entre todos los despliegues del gateway.

    Los limitadores del gateway son cubos: dejan pasar una ráfaga de N y además recargan, o sea,
    hasta 2N en el primer minuto. Aquí no hay ráfaga. El turno es común a todos los despliegues
    porque dos niveles pueden usar el mismo modelo y gastar la misma cuota.
    """

    def __init__(
        self, requests_per_minute: int, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        if requests_per_minute <= 0:
            raise ValueError("Las peticiones por minuto deben ser positivas.")
        self._interval = 60.0 / requests_per_minute
        self._clock = clock
        self._next = clock()

    async def acquire(self, requests: Sequence[RateLimitRequest]) -> RateLimitDecision:
        # Solo el ritmo: los tokens por minuto los sigue limitando `RateLimitedLLM`.
        now = self._clock()
        if now < self._next:
            return RateLimitDecision(False, retry_after=self._next - now, limited_by="eval_pace")
        self._next = now + self._interval
        return RateLimitDecision(True)


def paced_settings(settings: Settings, requests_per_minute: int) -> Settings:
    """El mismo gateway, pero esperando su turno en vez de rechazar a los 10 s de cola."""
    if settings.llm_gateway.engine == "litellm":
        raise ValueError(
            "--requests-per-minute necesita LLM_GATEWAY__ENGINE=native: LiteLLM lleva su límite"
        )
    pace = {"requests_per_minute": requests_per_minute, "max_queue_seconds": None}
    gateway = settings.llm_gateway.model_copy(update=pace)
    return settings.model_copy(update={"llm_gateway": gateway})


def _positive(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("debe ser mayor que 0")
    return number


def add_pace_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--requests-per-minute",
        type=_positive,
        help="Espacia las llamadas al modelo, reintentos incluidos (por defecto, sin límite)",
    )
