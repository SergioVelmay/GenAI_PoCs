"""Relectura del log (3.P6) contra el endpoint Kafka del emulador de Event Hubs, sin coste.

    docker compose --profile eventhubs up -d   (requiere EVENTHUBS_ACCEPT_EULA=Y)
    uv run pytest -m integration services/indexer/tests/test_kafka_replay.py

El tema `it.replay` es fijo (config.json del emulador): guarda también lo de ejecuciones
anteriores, así que los asertos miran solo los documentos de esta.
"""

from __future__ import annotations

import socket
import uuid

import pytest

from genaipocs_core.adapters.kafka import KafkaMessageBus, client_config
from genaipocs_core.adapters.memory import (
    HashingEmbedding,
    InMemoryIngestionLedger,
    InMemoryVectorStore,
)
from genaipocs_core.application.ingestion import DocumentIndexer, SentenceChunker
from genaipocs_core.config import KafkaSettings
from genaipocs_core.domain import DocumentType
from indexer.handler import IndexingHandler
from indexer.messages import DocumentPayload, IndexingCommand
from indexer.replay import replay_log

pytestmark = pytest.mark.integration

TOPIC = "it.replay"
SETTINGS = KafkaSettings()  # El emulador (valores por defecto), sin depender del .env.


@pytest.fixture(autouse=True)
def _emulator() -> None:
    try:
        socket.create_connection(("127.0.0.1", 9092), timeout=0.5).close()
    except OSError:
        pytest.skip("El emulador de Event Hubs no está arrancado en 127.0.0.1:9092")


def _indexer(ledger: InMemoryIngestionLedger) -> DocumentIndexer:
    return DocumentIndexer(
        index_name="knowledge-v2",
        chunker=SentenceChunker(max_words=40, overlap_words=0),
        embeddings=HashingEmbedding(64),
        store=InMemoryVectorStore(),
        ledger=ledger,
        pipeline_version="replay-test",
    )


def _document(document_id: str) -> DocumentPayload:
    return DocumentPayload(
        id=document_id,
        title=f"Guía {document_id}",
        doc_type=DocumentType.FAQ,
        language="es",
        content="Las entradas se pueden cambiar hasta 24 horas antes del evento. " * 3,
    )


async def test_a_new_group_rebuilds_the_index_from_the_log_in_key_order() -> None:
    run = uuid.uuid4().hex[:8]
    kept, deleted = f"replay-kept-{run}", f"replay-deleted-{run}"
    producer = KafkaMessageBus(client_config(SETTINGS), key_field="document_id")
    try:
        for command in (
            IndexingCommand.upsert(_document(kept)),
            IndexingCommand.upsert(_document(deleted)),
            # Misma clave que su alta: misma partición, así que la relectura lo aplica después.
            IndexingCommand.delete(deleted),
        ):
            await producer.publish(TOPIC, command.model_dump(mode="json"))
    finally:
        await producer.close()

    ledger = InMemoryIngestionLedger()
    report = await replay_log(
        SETTINGS,
        TOPIC,
        f"it.replay.{run}",
        IndexingHandler(_indexer(ledger)),
        timeout_s=60,
        retry_delay_ms=50,
        poll_timeout_s=0.5,
    )

    assert report.messages >= 3
    assert await ledger.get("knowledge-v2", kept) is not None
    assert await ledger.get("knowledge-v2", deleted) is None
