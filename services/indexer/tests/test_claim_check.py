"""Claim-check (3.P1): el mensaje lleva la ruta y el worker descarga, convierte e indexa."""

from __future__ import annotations

import argparse
import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest

from genaipocs_core.adapters.document_parsers import LocalDocumentParser
from genaipocs_core.adapters.document_sources import LocalDocumentSource
from genaipocs_core.adapters.memory import (
    HashingEmbedding,
    InMemoryIngestionLedger,
    InMemoryMessageBus,
    InMemoryVectorStore,
)
from genaipocs_core.application.ingestion import DocumentIndexer, DocumentLoader, SentenceChunker
from indexer.handler import IndexingHandler
from indexer.messages import DocumentPayload, IndexingCommand
from indexer.producer import build_commands, local_uris

TOPIC = "knowledge.documents"
DOCUMENTS = Path(__file__).resolve().parents[3] / "data" / "documents"


@dataclass
class Harness:
    bus: InMemoryMessageBus
    store: InMemoryVectorStore
    ledger: InMemoryIngestionLedger
    root: Path


@pytest.fixture
async def harness(tmp_path: Path) -> Harness:
    # Copia de data/documents: los tests borran y cambian ficheros.
    root = tmp_path / "documents"
    shutil.copytree(DOCUMENTS, root)
    bus = InMemoryMessageBus(max_deliveries=3)
    store, ledger = InMemoryVectorStore(), InMemoryIngestionLedger()
    indexer = DocumentIndexer(
        index_name="knowledge",
        chunker=SentenceChunker(max_words=40, overlap_words=0),
        embeddings=HashingEmbedding(64),
        store=store,
        ledger=ledger,
        pipeline_version="test",
    )
    loader = DocumentLoader(LocalDocumentSource(root), LocalDocumentParser())
    await bus.subscribe(TOPIC, IndexingHandler(indexer, loader))
    return Harness(bus, store, ledger, root)


def _uri(h: Harness, relative: str) -> str:
    return (h.root / relative).as_uri()


async def _publish(h: Harness, command: IndexingCommand) -> None:
    await h.bus.publish(TOPIC, command.model_dump(mode="json"))


async def test_upsert_by_reference_indexes_the_parsed_document(harness: Harness) -> None:
    uri = _uri(harness, "policy/partner-commissions-es.html")

    await _publish(harness, IndexingCommand.upsert_from(uri))
    indexed = len(harness.store)
    await _publish(harness, IndexingCommand.upsert_from(uri))  # Republicar: sin cambios.

    entry = await harness.ledger.get("knowledge", "partner-commissions-es")
    assert entry is not None and indexed == len(entry.chunk_ids) > 0
    assert len(harness.store) == indexed
    texts = " ".join(r.text for r in harness.store._records.values())
    assert "| Oro | 10.000 o más | 8 % | Semanal |" in texts
    record = next(iter(harness.store._records.values()))
    assert record.metadata["acl"] == "internal"
    assert record.metadata["source_uri"] == uri
    assert harness.bus.dead_letters == []


async def test_changed_object_is_reindexed_and_delete_needs_only_the_path(
    harness: Harness,
) -> None:
    path = harness.root / "faq" / "faq-accessibility-en.md"
    command = IndexingCommand.upsert_from(path.as_uri())
    await _publish(harness, command)
    before = await harness.ledger.get("knowledge", "faq-accessibility-en")

    path.write_text(path.read_text(encoding="utf-8") + "\nNew answer.\n", encoding="utf-8")
    await _publish(harness, command)
    after = await harness.ledger.get("knowledge", "faq-accessibility-en")
    await _publish(harness, IndexingCommand.delete("faq-accessibility-en"))

    assert before is not None and after is not None
    assert before.content_hash != after.content_hash
    assert len(harness.store) == 0


async def test_unreadable_formats_go_to_the_dlq_and_vanished_objects_are_skipped(
    harness: Harness,
) -> None:
    # El parser local no lee PDF: veneno (reintentar no lo arregla).
    await _publish(
        harness, IndexingCommand.upsert_from(_uri(harness, "venue_guide/venue-guide-ribera-es.pdf"))
    )
    # Borrado después de publicarse el alta: se omite sin DLQ (su borrado llegará aparte).
    await _publish(harness, IndexingCommand.upsert_from(_uri(harness, "faq/faq-gone-en.md")))
    # Ruta fuera de la carpeta permitida: veneno.
    await _publish(harness, IndexingCommand.upsert_from("s3://otro-bucket/faq/faq-a-en.md"))

    assert len(harness.bus.dead_letters) == 2
    assert len(harness.store) == 0


def test_command_accepts_the_document_or_its_path_but_not_both() -> None:
    document = DocumentPayload(
        id="faq-a-es", title="A", doc_type="faq", language="es", content="Texto."
    )

    with pytest.raises(ValueError, match="no ambos"):
        IndexingCommand(
            action="upsert",
            document_id="faq-a-es",
            document=document,
            source_uri="s3://d/faq/faq-a-es.md",
        )
    with pytest.raises(ValueError, match="no ambos"):
        IndexingCommand(action="upsert", document_id="faq-a-es")
    with pytest.raises(ValueError, match="no coincide"):
        IndexingCommand(action="upsert", document_id="otro", source_uri="s3://d/faq/faq-a-es.md")
    with pytest.raises(ValueError, match="ni ruta"):
        IndexingCommand(action="delete", document_id="faq-a-es", source_uri="s3://d/faq/a.md")
    with pytest.raises(ValueError, match="Tipo de documento"):
        IndexingCommand(action="upsert", document_id="faq-a-es", source_uri="s3://d/x/faq-a-es.md")


def test_producer_publishes_one_reference_per_document_and_skips_sidecars() -> None:
    uris = local_uris(DOCUMENTS)
    args = argparse.Namespace(
        delete=None, uri=["s3://d/faq/x-en.md"], documents=DOCUMENTS, limit=None
    )

    commands = build_commands(args)

    assert len(uris) == 3
    assert not any(uri.endswith(".metadata.json") for uri in uris)
    assert [c.document_id for c in commands] == [
        "x-en",
        "faq-accessibility-en",
        "partner-commissions-es",
        "venue-guide-ribera-es",
    ]
