"""Claim-check (3.P1) contra el S3 del AWS Emulator y Azurite, sin coste.

    docker compose --profile aws --profile azure up -d
    uv run pytest -m integration -k "s3_source or blob_source" packages/genaipocs_core/tests

Cada test sube un documento de `data/documents/` con sus metadatos codificados (como lo haría el
partner), lo descarga por su ruta con el origen real y lo convierte con el parser local. Cloud
Storage no tiene emulador oficial: su origen se prueba con dobles.
"""

from __future__ import annotations

import json
import socket
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from azure.storage.blob import ContentSettings
from azure.storage.blob.aio import BlobServiceClient, ContainerClient

from genaipocs_core.adapters.document_parsers import LocalDocumentParser
from genaipocs_core.adapters.document_sources import BlobDocumentSource, S3DocumentSource
from genaipocs_core.application.ingestion import DocumentLoader, encode_metadata
from genaipocs_core.domain import DocumentType
from genaipocs_core.ports import DocumentNotFoundError

pytestmark = pytest.mark.integration

DOCUMENTS = Path(__file__).resolve().parents[4] / "data" / "documents"
KEY = "policy/partner-commissions-es.html"


def _metadata() -> dict[str, str]:
    raw = json.loads((DOCUMENTS / f"{KEY}.metadata.json").read_text(encoding="utf-8"))
    # Con un título no ASCII: S3 y Blob lo rechazarían sin codificar.
    return encode_metadata({**raw, "title": "Comisiones para partners · Genaipocs"})


@pytest.fixture
def s3_bucket(aws_emulator: Callable[[str], Any]) -> Iterator[tuple[Any, str]]:
    client = aws_emulator("s3")
    bucket = f"it-docs-{uuid.uuid4().hex[:12]}"
    client.create_bucket(
        Bucket=bucket, CreateBucketConfiguration={"LocationConstraint": "eu-west-1"}
    )
    yield client, bucket
    for item in client.list_objects_v2(Bucket=bucket).get("Contents", []):
        client.delete_object(Bucket=bucket, Key=item["Key"])
    client.delete_bucket(Bucket=bucket)


async def test_s3_source_downloads_by_path_and_the_loader_builds_the_document(
    s3_bucket: tuple[Any, str],
) -> None:
    client, bucket = s3_bucket
    client.put_object(
        Bucket=bucket,
        Key=f"internal/{KEY}",
        Body=(DOCUMENTS / KEY).read_bytes(),
        ContentType="text/html",
        Metadata=_metadata(),
    )
    loader = DocumentLoader(S3DocumentSource(client, bucket), LocalDocumentParser())

    document = await loader.load(f"s3://{bucket}/internal/{KEY}")

    assert document.id == "partner-commissions-es"
    assert document.doc_type is DocumentType.POLICY
    assert document.title == "Comisiones para partners · Genaipocs"
    assert document.metadata["acl"] == "internal"
    assert "| Oro | 10.000 o más | 8 % | Semanal |" in document.content
    with pytest.raises(DocumentNotFoundError):
        await loader.load(f"s3://{bucket}/internal/policy/no-existe-es.html")


@pytest.fixture
async def container() -> AsyncIterator[ContainerClient]:
    try:
        socket.create_connection(("127.0.0.1", 10000), timeout=0.5).close()
    except OSError:
        pytest.skip("Azurite no está arrancado en 127.0.0.1:10000")
    async with BlobServiceClient.from_connection_string("UseDevelopmentStorage=true") as service:
        client = await service.create_container(f"it-docs-{uuid.uuid4().hex[:12]}")
        yield client
        await client.delete_container()


async def test_blob_source_downloads_by_the_event_url(container: ContainerClient) -> None:
    blob = container.get_blob_client(KEY)
    await blob.upload_blob(
        (DOCUMENTS / KEY).read_bytes(),
        metadata=_metadata(),
        content_settings=ContentSettings(content_type="text/html"),
    )
    # Mismo cliente de contenedor que construiría `from_settings` con la cadena de Azurite.
    source = BlobDocumentSource(
        ContainerClient.from_connection_string(
            "UseDevelopmentStorage=true", container.container_name
        )
    )
    try:
        loader = DocumentLoader(source, LocalDocumentParser())
        # La `url` del blob es la que trae el evento `BlobCreated` de Event Grid.
        document = await loader.load(blob.url)
        missing = blob.url.replace("partner-commissions-es", "no-existe-es")
        with pytest.raises(DocumentNotFoundError):
            await loader.load(missing)
    finally:
        await source.close()

    assert document.id == "partner-commissions-es"
    assert document.title == "Comisiones para partners · Genaipocs"
    assert document.metadata["source_uri"] == blob.url
    assert not source.accepts(blob.url.replace(container.container_name, "otro"))
