"""Relay del outbox (fase 10.5): lee eventos pendientes y los publica en el broker.

- Reserva un lote (`claim`), publica uno a uno y marca los publicados. Si el broker falla con
  un evento, ese evento vuelve a la cola con *backoff* exponencial y el resto sigue.
- Si el relay cae a mitad, la reserva vence y otro relay (u otra réplica) lo retoma.
- Si lo que falla es la base de datos, el bucle espera cada vez más entre intentos y no llena los
  registros con la misma traza (13.7).
- Varios relays en paralelo no se pisan (`FOR UPDATE SKIP LOCKED`): se escala como cualquier
  consumidor. El atraso (`backlog`) es la métrica para alertar o autoescalar.

Equivalentes gestionados: *change data capture* (Debezium sobre el WAL de PostgreSQL), el
*change feed* de Cosmos DB o DynamoDB Streams + EventBridge Pipes. Leen el log de la base de
datos en vez de una tabla, sin *polling*.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from genaipocs_core.application.telemetry import get_telemetry, metrics
from genaipocs_core.ports import MessageBusPort
from genaipocs_core.ports.outbox import OutboxStore

logger = logging.getLogger(__name__)


def _exponential(base: float, attempt: int, cap: float) -> float:
    """`base · 2^(attempt-1)` con tope. El exponente se acota: con un fallo de muchas horas,
    `2.0 ** 1024` lanza `OverflowError`."""
    return min(cap, base * 2.0 ** min(attempt - 1, 32))


class OutboxRelay:
    def __init__(
        self,
        store: OutboxStore,
        bus: MessageBusPort,
        *,
        batch_size: int = 100,
        lease_seconds: float = 30.0,
        max_backoff_seconds: float = 60.0,
        topic_prefix: str = "",
    ) -> None:
        self._store = store
        self._bus = bus
        self._batch_size = batch_size
        self._lease = lease_seconds
        self._max_backoff = max_backoff_seconds
        self._prefix = topic_prefix
        self.published = 0
        self.failed = 0

    async def run_once(self) -> int:
        """Un lote. Devuelve cuántos eventos se publicaron."""
        events = await self._store.claim(
            limit=self._batch_size, lease_seconds=self._lease, topic_prefix=self._prefix
        )
        done: list[int] = []
        telemetry = get_telemetry()
        for event in events:
            try:
                # Continúa la traza de quien escribió el evento (guardada en el outbox), no la
                # del bucle del relay: si no, cada caso se partiría en dos trazas.
                with telemetry.span(
                    "outbox.relay",
                    parent=event.headers,
                    attributes={
                        "genaipocs.outbox.event_id": event.id,
                        "genaipocs.outbox.attempts": event.attempts,
                    },
                ):
                    await self._bus.publish(event.topic, event.payload, headers=event.headers)
            except Exception as exc:
                self.failed += 1
                retry = _exponential(1.0, event.attempts, self._max_backoff)
                logger.warning(
                    "Outbox %d no publicado (%s): reintento en %.0f s", event.id, exc, retry
                )
                await self._store.release(event.id, error=str(exc), retry_in_seconds=retry)
                continue
            done.append(event.id)
        if done:
            # Si se cae justo aquí, estos eventos se publicarán otra vez: at-least-once.
            await self._store.mark_published(done)
            self.published += len(done)
        return len(done)

    async def drain(self, *, max_rounds: int = 100) -> int:
        """Publica hasta vaciar lo disponible (tests y arranque)."""
        total = 0
        for _ in range(max_rounds):
            published = await self.run_once()
            total += published
            if published == 0:
                break
        return total

    async def report_backlog(self) -> int:
        """Mide el atraso y lo publica como métrica (la base de la alerta de cola atascada)."""
        backlog = await self._store.backlog(topic_prefix=self._prefix)
        metrics.outbox_backlog(backlog, topic_prefix=self._prefix)
        return backlog

    async def run(
        self,
        stop: asyncio.Event,
        *,
        idle_seconds: float = 0.5,
        backlog_every_seconds: float = 15.0,
        max_error_wait_seconds: float = 30.0,
    ) -> None:
        """Bucle del relay: sin trabajo, espera `idle_seconds` (o hasta que se pida parar).

        Tras un error del almacén espera el doble cada vez, hasta `max_error_wait_seconds`, y
        vuelve al ritmo normal con el primer ciclo bueno. La traza completa se escribe solo en el
        primer fallo de la racha: los registros de la nube se pagan por volumen.

        El atraso se mide cada `backlog_every_seconds`, no en cada vuelta: es un `COUNT` sobre
        la tabla y el relay da varias vueltas por segundo.
        """
        loop = asyncio.get_running_loop()
        next_report = loop.time()
        failures = 0
        while not stop.is_set():
            try:
                published = await self.run_once()
                if loop.time() >= next_report:
                    # Antes de medir: si solo falla la medida, la vuelta siguiente publica sin ella
                    # y la racha de errores se corta, en lugar de frenar los eventos.
                    next_report = loop.time() + backlog_every_seconds
                    await self.report_backlog()
            except Exception as exc:
                failures += 1
                wait = _exponential(2 * idle_seconds, failures, max_error_wait_seconds)
                if failures == 1:
                    logger.exception("Fallo del relay del outbox: reintento en %.0f s", wait)
                else:
                    reason = (str(exc).splitlines() or [""])[0]
                    logger.error(
                        "El relay sigue fallando (intento %d, %s: %s): reintento en %.0f s",
                        failures,
                        type(exc).__name__,
                        reason,
                        wait,
                    )
                await self._pause(stop, wait)
                continue
            if failures:
                logger.info("Relay del outbox recuperado tras %d intentos fallidos", failures)
                failures = 0
            if published == 0:
                await self._pause(stop, idle_seconds)

    async def _pause(self, stop: asyncio.Event, seconds: float) -> None:
        """Espera `seconds`, o menos si se pide parar: el cierre ordenado no se alarga."""
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), seconds)
