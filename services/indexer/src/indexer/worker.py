"""Worker: consume la cola e indexa. Escala en horizontal lanzando más procesos (competing
consumers); dentro de cada proceso, `INDEXER__PREFETCH` mensajes se procesan a la vez.

Uso:
    uv run python -m indexer.worker
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from genaipocs_core.adapters.documents_factory import open_document_loader
from genaipocs_core.config import get_settings
from indexer.bootstrap import open_pipeline
from indexer.handler import IndexingHandler
from indexer.messaging import open_bus
from indexer.settings import IndexerSettings

logger = logging.getLogger("indexer.worker")


async def run() -> None:
    settings = get_settings()
    config = IndexerSettings()
    async with (
        open_pipeline(settings, config) as pipeline,
        open_document_loader(settings) as loader,
        open_bus(settings, config) as bus,
    ):
        await bus.subscribe(config.topic, IndexingHandler(pipeline.indexer, loader))
        logger.info(
            "Escuchando '%s' en %s con el motor %s (prefetch=%d). Ctrl+C para parar.",
            config.topic,
            config.broker,
            config.engine,
            config.prefetch,
        )
        # Si la escucha muere, el proceso termina con error y la plataforma lo reinicia.
        await bus.watch()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s pid=%(process)d %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("aio_pika").setLevel(logging.WARNING)
    logging.getLogger("aiormq").setLevel(logging.WARNING)
    logging.getLogger("azure").setLevel(logging.WARNING)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(run())


if __name__ == "__main__":
    main()
