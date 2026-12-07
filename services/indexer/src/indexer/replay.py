"""Relectura del log (3.P6): reconstruir un índice leyendo el tema Kafka desde el principio.

Lo que una cola no permite: lo confirmado en RabbitMQ, SQS, Service Bus o Pub/Sub ya no existe; en
un log sigue ahí mientras dure la retención. Un **grupo de consumidores nuevo** empieza por el
principio (`auto.offset.reset = earliest`) y no molesta a los workers, que siguen con su grupo
(`<tema>.worker`) y sus offsets.

Para qué sirve en Genaipocs: cambiar el troceo o el modelo de embeddings y reconstruir el índice
nuevo con todo lo publicado, sin pedir a nadie que vuelva a publicar; o reparar un índice borrado.

Uso (índice nuevo, el actual sigue sirviendo):
    INDEXER__BROKER=kafka INDEXER__INDEX_NAME=knowledge-v2 \\
        uv run python -m indexer.replay --group knowledge.documents.replay-v2

Con un grupo que ya existe, continúa donde lo dejó (relectura reanudable). Termina cuando el grupo
llega al final del log que había al empezar: lo publicado después lo recogen los workers.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
from dataclasses import dataclass

from genaipocs_core.adapters.documents_factory import open_document_loader
from genaipocs_core.adapters.kafka import KafkaMessageBus, client_config, lag, log_end
from genaipocs_core.config import KafkaSettings, get_settings
from genaipocs_core.ports import Message, MessageHandler
from indexer.bootstrap import open_pipeline
from indexer.handler import IndexingHandler
from indexer.settings import IndexerSettings

logger = logging.getLogger("indexer.replay")
CHECK_EVERY_S = 0.5


@dataclass(frozen=True, slots=True)
class ReplayReport:
    group: str
    messages: int
    # Offset final de cada partición al empezar: hasta ahí llegó la relectura.
    end: dict[int, int]


async def replay_log(
    settings: KafkaSettings,
    topic: str,
    group: str,
    handler: MessageHandler,
    *,
    timeout_s: float = 600,
    max_deliveries: int = 5,
    retry_delay_ms: int = 1_000,
    poll_timeout_s: float = 1.0,
) -> ReplayReport:
    config = client_config(settings)
    end = await asyncio.to_thread(log_end, config, topic)
    processed = 0

    async def counting(message: Message) -> None:
        nonlocal processed
        await handler(message)
        processed += 1

    bus = KafkaMessageBus(
        config,
        consumer_group=group,
        key_field=settings.key_field,
        max_deliveries=max_deliveries,
        retry_delay_ms=retry_delay_ms,
        poll_timeout_s=poll_timeout_s,
    )
    try:
        await bus.subscribe(topic, counting)
        for _ in range(max(1, int(timeout_s / CHECK_EVERY_S))):
            if await asyncio.to_thread(lag, config, group, end) == 0:
                break
            await asyncio.sleep(CHECK_EVERY_S)
        else:
            raise TimeoutError(f"La relectura de {topic} no llegó al final en {timeout_s} s.")
    finally:
        await bus.close()
    return ReplayReport(group, processed, {tp.partition: tp.offset for tp in end})


async def run(group: str, timeout_s: float) -> ReplayReport:
    settings = get_settings()
    config = IndexerSettings()
    async with (
        open_pipeline(settings, config) as pipeline,
        open_document_loader(settings) as loader,
    ):
        report = await replay_log(
            settings.kafka,
            config.topic,
            group,
            IndexingHandler(pipeline.indexer, loader),
            timeout_s=timeout_s,
            max_deliveries=config.max_deliveries,
            retry_delay_ms=config.retry_delay_ms,
        )
    logger.info(
        "Relectura de '%s' en el índice '%s' con el grupo %s: %d mensajes (final %s).",
        config.topic,
        config.index_name,
        report.group,
        report.messages,
        report.end,
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--group", required=True, help="Grupo de consumidores de la relectura.")
    parser.add_argument("--timeout", type=float, default=600, help="Segundos como máximo.")
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(run(args.group, args.timeout))


if __name__ == "__main__":
    main()
