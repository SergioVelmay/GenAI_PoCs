"""Workers del flujo asíncrono. TIENE COSTE (cada caso llama al LLM).

Cada rol es un consumidor independiente: se escala con más procesos del rol con más cola
(competing consumers), igual que el indexer de la fase 3.

    docker compose up -d                               # PostgreSQL + RabbitMQ
    uv run python -m orchestrator.worker               # todos los roles en un proceso
    uv run python -m orchestrator.worker triage        # solo el triaje
    uv run python -m orchestrator.worker refunds knowledge
    uv run python -m orchestrator.worker relay         # solo el relay del outbox (fase 10.5)
    uv run python -m orchestrator.worker review        # decisiones de case.reviews (9.G5)
    ORCHESTRATOR__SPECIALISTS=a2a uv run python -m orchestrator.worker   # especialistas A2A
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import signal
from contextlib import AsyncExitStack

from genaipocs_core.adapters.messaging_factory import open_message_bus
from genaipocs_core.adapters.otel import setup_observability, shutdown_telemetry
from genaipocs_core.application.orchestration import SpecialistAgent, TriageAgent
from genaipocs_core.application.outbox import OutboxRelay
from genaipocs_core.config import get_settings
from genaipocs_core.domain import Specialist
from genaipocs_core.ports import MessageBusPort
from orchestrator.async_flow import CaseReviewService, subscribe_workers
from orchestrator.bootstrap import open_outbox, open_remote_specialists, open_specialist_deps
from orchestrator.settings import OrchestratorSettings
from orchestrator.specialists import build_approval_service, build_specialist

logger = logging.getLogger("orchestrator.worker")
# Cierre de las colas al recibir SIGTERM. Menos que el plazo más corto de las tres nubes (Cloud Run,
# 10 s; ECS y Container Apps, 30 s): tiene que quedar sitio para vaciar la telemetría.
SHUTDOWN_SECONDS = 5.0
ROLES = ("triage", *(s.value for s in Specialist), "review", "relay")


def stop_on_sigterm(loop: asyncio.AbstractEventLoop) -> asyncio.Event:
    """Se activa cuando la plataforma para el contenedor.

    Como PID 1, un proceso sin manejador ignora SIGTERM: ECS, Container Apps o Cloud Run esperan
    todo el plazo, lo matan con SIGKILL y se pierde el último lote de trazas.
    """
    stop = asyncio.Event()
    with contextlib.suppress(NotImplementedError):  # Windows: se para con Ctrl+C.
        loop.add_signal_handler(signal.SIGTERM, stop.set)
    return stop


async def until_stopped(terminated: asyncio.Event, bus: MessageBusPort) -> BaseException | None:
    """Espera a lo primero que ocurra: SIGTERM (`None`) o una escucha muerta (su error)."""
    signalled = asyncio.create_task(terminated.wait())
    listening = asyncio.create_task(bus.watch())
    waiting = {signalled, listening}
    try:
        done, _ = await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in waiting:
            task.cancel()
    # Con las dos a la vez manda SIGTERM: la réplica se iba a parar igualmente.
    return None if signalled in done else listening.exception()


async def run(roles: list[str]) -> None:
    # Lo primero: el SIGTERM también puede llegar mientras arranca.
    terminated = stop_on_sigterm(asyncio.get_running_loop())
    settings = get_settings()
    setup_observability(settings, service_name="orchestrator_worker")
    config = OrchestratorSettings()
    wanted = [Specialist(r) for r in roles if r not in ("triage", "review", "relay")]
    agents = [r for r in roles if r != "relay"]
    local = config.specialists == "inprocess"
    knowledge = local and any(s is not Specialist.CREATIVE for s in wanted)
    async with AsyncExitStack() as stack:
        if agents:
            deps, cases = await stack.enter_async_context(
                open_specialist_deps(settings, knowledge=knowledge, name="orchestrator-worker")
            )
            specialists: dict[Specialist, SpecialistAgent] = (
                {s: build_specialist(s, deps) for s in wanted}
                if local
                else await stack.enter_async_context(open_remote_specialists(settings, wanted))
            )
        # Después de lo que usan los casos: al parar se cierra antes, y un caso a medias se corta en
        # vez de fallar contra una base de datos ya cerrada.
        bus = await stack.enter_async_context(
            open_message_bus(
                settings,
                config.broker,
                prefetch=config.prefetch,
                max_deliveries=config.max_deliveries,
                retry_delay_ms=config.retry_delay_ms,
            )
        )
        if agents:
            topics = await subscribe_workers(
                bus,
                cases,
                triage=TriageAgent(deps.llm) if "triage" in roles else None,
                specialists=specialists,
                # La revisión no llama al LLM: decide una persona (o vence el SLA).
                review=CaseReviewService(cases, build_approval_service(deps))
                if "review" in roles
                else None,
            )
            logger.info(
                "Escuchando %s en %s (especialistas %s).", topics, config.broker, config.specialists
            )
        if "relay" in roles:
            # Sin relay, los cambios de estado se guardan pero sus eventos esperan en el outbox.
            outbox = await stack.enter_async_context(open_outbox(settings, "orchestrator-relay"))
            relay = OutboxRelay(outbox, bus, batch_size=config.relay_batch_size)
            stop = asyncio.Event()
            task = asyncio.create_task(relay.run(stop, idle_seconds=config.relay_idle_seconds))
            stack.push_async_callback(lambda: task)
            stack.callback(stop.set)
            logger.info("Relay del outbox activo (lotes de %d).", config.relay_batch_size)
        logger.info("Ctrl+C para parar.")
        failure = await until_stopped(terminated, bus)
        logger.log(
            logging.ERROR if failure else logging.INFO,
            "%s: se cierran las colas; lo que quede a medias vuelve a la cola.",
            failure or "SIGTERM",
        )
        # `asyncio.wait` no espera al vencer. `wait_for` cancelaría el primer cierre y esperaría a
        # los demás sin plazo: la pila captura la cancelación y sigue cerrando.
        closing = asyncio.create_task(stack.pop_all().aclose())
        done, _ = await asyncio.wait({closing}, timeout=SHUTDOWN_SECONDS)
        if not done:
            logger.warning("El cierre pasa de %.0f s: se deja a medias.", SHUTDOWN_SECONDS)
        elif (error := closing.exception()) is not None:
            if failure is None:
                raise error  # Un fallo al cerrar no se calla.
            logger.error("Además, el cierre ha fallado: %r", error)
        if failure is not None:
            # Salida distinta de 0: la plataforma reinicia el contenedor.
            raise failure


def main() -> None:
    parser = argparse.ArgumentParser(description="Workers del flujo asíncrono de casos")
    parser.add_argument("roles", nargs="*", choices=ROLES, help="Por defecto, todos")
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s pid=%(process)d %(levelname)s %(name)s: %(message)s",
    )
    for noisy in ("aio_pika", "aiormq", "httpx", "azure"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    with contextlib.suppress(KeyboardInterrupt), asyncio.Runner() as runner:
        try:
            runner.run(run(args.roles or list(ROLES)))
        finally:
            # Antes de cerrar el bucle, que espera a los hilos (el *long polling* de SQS, 20 s).
            shutdown_telemetry()


if __name__ == "__main__":
    main()
