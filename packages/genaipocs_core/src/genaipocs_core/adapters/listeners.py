"""Escuchas de un broker: si una muere, el proceso se entera (14 B.6c).

Sin esto, una tarea de escucha que falla (un permiso sin propagar, una cola borrada) deja el worker
vivo sin consumir nada, y la plataforma no lo reinicia porque para ella sigue en marcha.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Coroutine
from functools import partial
from typing import Any

from genaipocs_core.ports.messaging import ListenerStoppedError

logger = logging.getLogger(__name__)


class Listeners:
    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[None]] = set()
        self._closing = False
        self._stopped = asyncio.Event()
        self._failure: ListenerStoppedError | None = None

    def start(self, topic: str, listening: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(listening, name=f"listen {topic}")
        self._tasks.add(task)
        task.add_done_callback(partial(self._done, topic))

    def fail(self, topic: str, cause: BaseException | None) -> None:
        """Solo cuenta la primera: el proceso termina con ella."""
        logger.error("La escucha de %s ha muerto: %r", topic, cause)
        if self._failure is None:
            self._failure = ListenerStoppedError(topic)
            self._failure.__cause__ = cause
            self._stopped.set()

    async def watch(self) -> None:
        await self._stopped.wait()
        assert self._failure is not None
        raise self._failure

    async def close(self, *, cancel: bool = True) -> None:
        """Con `cancel=False`, espera a que cada escucha termine sola."""
        self._closing = True
        tasks = list(self._tasks)
        if cancel:
            for task in tasks:
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def _done(self, topic: str, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        # Al cerrar, que la escucha termine es lo esperado.
        if not self._closing:
            self.fail(topic, None if task.cancelled() else task.exception())


async def isolated(topic: str, message_id: object, handling: Awaitable[None]) -> None:
    """Un fallo al confirmar, devolver o mandar a la DLQ un mensaje no para la escucha.

    El mensaje queda sin confirmar: el broker lo entrega otra vez y lo absorbe la idempotencia del
    handler. Si lo que falla es la conexión o el permiso, fallará también la siguiente recepción.
    """
    try:
        await handling
    except Exception:
        logger.warning(
            "No se pudo cerrar %s de %s: se volverá a entregar.", message_id, topic, exc_info=True
        )
