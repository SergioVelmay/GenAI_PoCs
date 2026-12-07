"""Eventos "documento publicado" (3.P4): avisos de las tres nubes → `sync` → índice = bucket.

Los avisos de `storage_events/` tienen la forma documentada de cada nube (el de AWS es el que
entrega el AWS Emulator; los de Azure y GCP, de la documentación, hasta capturar los reales).
El bucket es un doble que entiende las tres rutas, para probar el handler sin red.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest

from genaipocs_core.adapters.document_parsers import LocalDocumentParser
from genaipocs_core.adapters.memory import (
    HashingEmbedding,
    InMemoryIngestionLedger,
    InMemoryMessageBus,
    InMemoryVectorStore,
)
from genaipocs_core.application.ingestion import DocumentIndexer, DocumentLoader, SentenceChunker
from genaipocs_core.ports import DocumentNotFoundError, SourceObject
from indexer.events import UnknownEventError, is_storage_event, storage_event_uri
from indexer.handler import IndexingHandler
from indexer.messages import IndexingCommand

TOPIC = "knowledge.documents"
EVENTS = Path(__file__).parent / "storage_events"
DOCUMENTS = Path(__file__).resolve().parents[3] / "data" / "documents"
KEY = "faq/faq-accessibility-en.md"
PREFIXES = (
    "https://stgenaipocsdevswc001.blob.core.windows.net/documents/",
    "s3://genaipocs-dev-documents/",
    "gs://genaipocs-dev-documents/",
)


def _event(name: str) -> dict[str, Any]:
    payload: dict[str, Any] = json.loads((EVENTS / name).read_text(encoding="utf-8"))
    return payload


class FakeBucket:
    """El mismo contenido visto desde Blob, S3 y Cloud Storage."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.fetches = 0

    def put(self, key: str) -> None:
        self.objects[key] = (DOCUMENTS / key).read_bytes()

    def accepts(self, uri: str) -> bool:
        return uri.startswith(PREFIXES)

    async def fetch(self, uri: str) -> SourceObject:
        self.fetches += 1
        prefix = next(p for p in PREFIXES if uri.startswith(p))
        key = unquote(uri.removeprefix(prefix))
        if key not in self.objects:
            raise DocumentNotFoundError(uri)
        return SourceObject(uri, self.objects[key], metadata={"language": "en", "acl": "public"})


@pytest.fixture
async def setup() -> tuple[InMemoryMessageBus, FakeBucket, InMemoryIngestionLedger]:
    bus, bucket, ledger = (
        InMemoryMessageBus(max_deliveries=3),
        FakeBucket(),
        InMemoryIngestionLedger(),
    )
    indexer = DocumentIndexer(
        index_name="knowledge",
        chunker=SentenceChunker(max_words=40, overlap_words=0),
        embeddings=HashingEmbedding(64),
        store=InMemoryVectorStore(),
        ledger=ledger,
        pipeline_version="test",
    )
    await bus.subscribe(
        TOPIC, IndexingHandler(indexer, DocumentLoader(bucket, LocalDocumentParser()))
    )
    return bus, bucket, ledger


# ---------- Traducción: un aviso → una ruta ----------


@pytest.mark.parametrize(
    ("name", "uri"),
    [
        ("azure_blob_created.cloudevent.json", PREFIXES[0] + KEY),
        ("azure_blob_deleted.eventgrid.json", PREFIXES[0] + KEY),
        ("aws_object_created.eventbridge.json", PREFIXES[1] + KEY),
        ("aws_object_deleted.eventbridge.json", PREFIXES[1] + KEY),
        ("gcs_object_finalize.json_api_v1.json", PREFIXES[2] + KEY),
    ],
)
def test_each_cloud_notice_points_to_the_same_document(name: str, uri: str) -> None:
    payload = _event(name)

    assert is_storage_event(payload)
    assert storage_event_uri(payload) == uri
    command = IndexingCommand.sync_from(uri)
    assert (command.action, command.document_id) == ("sync", "faq-accessibility-en")


def test_own_commands_are_not_storage_events() -> None:
    command = IndexingCommand.delete("faq-accessibility-en").model_dump(mode="json")

    assert not is_storage_event(command)


@pytest.mark.parametrize(
    "change",
    [
        {"type": "Microsoft.Storage.BlobTierChanged"},
        {"data": {"url": PREFIXES[0] + "faq/"}},  # Carpeta (HNS)
        {"data": {"url": PREFIXES[0] + KEY + ".metadata.json"}},  # Sidecar local subido
    ],
)
def test_notices_that_are_not_about_a_document_are_ignored(change: dict[str, Any]) -> None:
    payload = _event("azure_blob_created.cloudevent.json") | change

    assert storage_event_uri(payload) is None


def test_s3_events_other_than_created_or_deleted_are_ignored() -> None:
    payload = _event("aws_object_created.eventbridge.json") | {
        "detail-type": "Object Restore Completed"
    }

    assert storage_event_uri(payload) is None


def test_s3_keys_are_percent_encoded_for_the_source() -> None:
    payload = _event("aws_object_created.eventbridge.json")
    payload["detail"]["object"]["key"] = "faq/partner a/faq-accessibility-en.md"

    assert storage_event_uri(payload) == PREFIXES[1] + "faq/partner%20a/faq-accessibility-en.md"


def test_a_notice_without_its_object_is_rejected() -> None:
    payload = _event("aws_object_created.eventbridge.json")
    del payload["detail"]["object"]

    with pytest.raises(UnknownEventError, match="key"):
        storage_event_uri(payload)


# ---------- Handler: el índice acaba como el bucket ----------


@pytest.mark.parametrize(
    ("created", "deleted"),
    [
        ("azure_blob_created.cloudevent.json", "azure_blob_deleted.eventgrid.json"),
        ("aws_object_created.eventbridge.json", "aws_object_deleted.eventbridge.json"),
        # Cloud Storage manda el recurso del objeto también al borrar: la acción la da el bucket.
        ("gcs_object_finalize.json_api_v1.json", "gcs_object_finalize.json_api_v1.json"),
    ],
)
async def test_upload_indexes_and_delete_removes_in_every_cloud(
    setup: tuple[InMemoryMessageBus, FakeBucket, InMemoryIngestionLedger],
    created: str,
    deleted: str,
) -> None:
    bus, bucket, ledger = setup

    bucket.put(KEY)
    await bus.publish(TOPIC, _event(created))
    indexed = await ledger.get("knowledge", "faq-accessibility-en")
    del bucket.objects[KEY]
    await bus.publish(TOPIC, _event(deleted))

    assert indexed is not None and indexed.chunk_ids
    assert await ledger.get("knowledge", "faq-accessibility-en") is None
    assert bus.dead_letters == []


async def test_out_of_order_notices_end_with_the_bucket_state(
    setup: tuple[InMemoryMessageBus, FakeBucket, InMemoryIngestionLedger],
) -> None:
    bus, bucket, ledger = setup
    bucket.put(KEY)  # Se borró y se volvió a subir: el aviso del borrado llega el último.

    await bus.publish(TOPIC, _event("aws_object_created.eventbridge.json"))
    await bus.publish(TOPIC, _event("aws_object_deleted.eventbridge.json"))

    assert await ledger.get("knowledge", "faq-accessibility-en") is not None


async def test_a_gcs_overwrite_does_not_remove_the_new_version(
    setup: tuple[InMemoryMessageBus, FakeBucket, InMemoryIngestionLedger],
) -> None:
    bus, bucket, ledger = setup
    bucket.put(KEY)
    # Sobrescribir en Cloud Storage: OBJECT_FINALIZE de la nueva y OBJECT_DELETE de la anterior,
    # en cualquier orden y con el mismo cuerpo (el recurso del objeto).
    for _ in range(2):
        await bus.publish(TOPIC, _event("gcs_object_finalize.json_api_v1.json"))

    assert await ledger.get("knowledge", "faq-accessibility-en") is not None


async def test_a_delete_of_something_never_indexed_is_not_an_error(
    setup: tuple[InMemoryMessageBus, FakeBucket, InMemoryIngestionLedger],
) -> None:
    bus, bucket, _ = setup

    await bus.publish(TOPIC, _event("azure_blob_deleted.eventgrid.json"))

    assert bucket.fetches == 1 and bus.dead_letters == []


async def test_ignored_notices_do_not_touch_the_bucket(
    setup: tuple[InMemoryMessageBus, FakeBucket, InMemoryIngestionLedger],
) -> None:
    bus, bucket, _ = setup
    payload = _event("azure_blob_created.cloudevent.json") | {
        "type": "Microsoft.Storage.BlobTierChanged"
    }

    await bus.publish(TOPIC, payload)

    assert bucket.fetches == 0 and bus.dead_letters == []


@pytest.mark.parametrize(
    "key",
    ["unknown-type/faq-accessibility-en.md", "faq/bad name.md", "faq-accessibility-en.md"],
)
async def test_a_document_path_that_breaks_the_convention_goes_to_the_dlq(
    setup: tuple[InMemoryMessageBus, FakeBucket, InMemoryIngestionLedger], key: str
) -> None:
    bus, bucket, _ = setup
    payload = _event("aws_object_created.eventbridge.json")
    payload["detail"]["object"]["key"] = key

    await bus.publish(TOPIC, payload)

    assert len(bus.dead_letters) == 1 and bucket.fetches == 0


async def test_a_foreign_bucket_goes_to_the_dlq_without_downloading(
    setup: tuple[InMemoryMessageBus, FakeBucket, InMemoryIngestionLedger],
) -> None:
    bus, bucket, _ = setup
    payload = _event("aws_object_created.eventbridge.json")
    payload["detail"]["bucket"]["name"] = "someone-else"

    await bus.publish(TOPIC, payload)

    assert len(bus.dead_letters) == 1 and bucket.fetches == 0


def test_sync_carries_only_the_path() -> None:
    with pytest.raises(ValueError, match="sync"):
        IndexingCommand(action="sync", document_id="faq-accessibility-en")
