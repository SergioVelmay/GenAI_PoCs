"""Claim-check (3.P1): ruta → origen → parser → `KnowledgeDocument`, sin red ni coste."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import ClientError

from genaipocs_core.adapters.document_parsers import LocalDocumentParser, html_to_markdown
from genaipocs_core.adapters.document_sources import (
    GcsDocumentSource,
    LocalDocumentSource,
    RoutingDocumentSource,
    S3DocumentSource,
)
from genaipocs_core.application.ingestion import (
    DocumentLoader,
    decode_metadata,
    encode_metadata,
    object_reference,
)
from genaipocs_core.domain import DocumentType
from genaipocs_core.ports import DocumentNotFoundError, DocumentRejectedError, SourceObject

DOCUMENTS = Path(__file__).resolve().parents[3] / "data" / "documents"


class FakeSource:
    def __init__(self, objects: dict[str, SourceObject]) -> None:
        self.objects = objects
        self.fetched: list[str] = []

    def accepts(self, uri: str) -> bool:
        return uri.startswith("mem://")

    async def fetch(self, uri: str) -> SourceObject:
        self.fetched.append(uri)
        if uri not in self.objects:
            raise DocumentNotFoundError(uri)
        return self.objects[uri]


def _object(uri: str, text: str, **metadata: str) -> SourceObject:
    return SourceObject(uri, text.encode(), "", encode_metadata(metadata))


# --- Convenciones -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "uri",
    [
        "s3://docs/faq/faq-madrid-es.pdf",
        "gs://docs/public/faq/faq-madrid-es.pdf",
        "https://acct.blob.core.windows.net/documents/faq/faq-madrid-es.pdf",
        "http://127.0.0.1:10000/devstoreaccount1/documents/faq/faq-madrid-es.pdf",
        "file:///C:/repo/data/documents/faq/faq-madrid-es.PDF",
    ],
)
def test_object_reference_reads_id_and_type_from_the_path_in_every_cloud(uri: str) -> None:
    reference = object_reference(uri)

    assert (reference.document_id, reference.doc_type) == ("faq-madrid-es", DocumentType.FAQ)
    assert reference.extension == ".pdf"


@pytest.mark.parametrize(
    "uri",
    [
        "s3://docs/faq-madrid-es.pdf",  # Sin carpeta de tipo.
        "s3://docs/contracts/faq-madrid-es.pdf",  # Tipo desconocido.
        "s3://docs/faq/faq-madrid-es",  # Sin extensión.
        "s3://docs/faq/faq%20madrid.pdf",  # Espacio: no es un id válido.
    ],
)
def test_object_reference_rejects_paths_outside_the_convention(uri: str) -> None:
    with pytest.raises(DocumentRejectedError):
        object_reference(uri)


def test_metadata_travel_as_ascii_and_come_back_intact() -> None:
    original = {"title": "Guía del recinto: Teatro de la Ribera", "city": "sevilla"}

    encoded = encode_metadata(original)

    assert all(value.isascii() for value in encoded.values())
    assert encoded["city"] == "sevilla"  # Lo que ya es ASCII no cambia.
    # S3 devuelve las claves en minúsculas: se normalizan igual en las tres nubes.
    assert decode_metadata({k.upper(): v for k, v in encoded.items()}) == original


# --- Loader -------------------------------------------------------------------------------------


async def test_loader_builds_the_document_from_path_metadata_and_parsed_text() -> None:
    uri = "mem://bucket/policy/partner-terms-es.md"
    source = FakeSource(
        {uri: _object(uri, "# Condiciones\n\nTexto.", language="es", city="málaga", acl="public")}
    )

    document = await DocumentLoader(source, LocalDocumentParser()).load(uri)

    assert document.id == "partner-terms-es"
    assert document.doc_type is DocumentType.POLICY
    assert document.title == "Condiciones"  # Sin metadato `title`: el primer título.
    assert document.language == "es"
    assert document.content == "# Condiciones\n\nTexto."
    assert document.metadata == {
        "city": "málaga",
        "acl": "public",
        "source_uri": uri,
        "parser": "local",
    }


async def test_loader_prefers_the_title_metadata_and_closes_the_acl_by_default() -> None:
    uri = "mem://bucket/handbook/ops-es.md"
    source = FakeSource({uri: _object(uri, "Sin títulos.", language="es", title="Manual")})

    document = await DocumentLoader(source, LocalDocumentParser()).load(uri)

    assert document.title == "Manual"
    # Sin `acl` en el objeto: la decide el dominio por el tipo (handbook = interno).
    assert document.metadata["acl"] == "internal"


async def test_reserved_metadata_cannot_override_what_the_path_says() -> None:
    uri = "mem://bucket/faq/faq-a-es.md"
    source = FakeSource(
        {uri: _object(uri, "# A", language="es", document_id="otro", source_uri="s3://x/y")}
    )

    document = await DocumentLoader(source, LocalDocumentParser()).load(uri)

    assert document.id == "faq-a-es"
    assert document.metadata["source_uri"] == uri
    assert "document_id" not in document.metadata


@pytest.mark.parametrize(
    ("text", "metadata"),
    [("# A", {}), ("# A", {"language": "spanish"}), ("   ", {"language": "es"})],
    ids=["sin-idioma", "idioma-invalido", "sin-texto"],
)
async def test_loader_rejects_objects_without_language_or_text(
    text: str, metadata: dict[str, str]
) -> None:
    uri = "mem://bucket/faq/faq-a-es.md"
    source = FakeSource({uri: _object(uri, text, **metadata)})

    with pytest.raises(DocumentRejectedError):
        await DocumentLoader(source, LocalDocumentParser()).load(uri)


async def test_loader_rejects_foreign_uris_before_downloading_anything() -> None:
    source = FakeSource({})

    with pytest.raises(DocumentRejectedError):
        await DocumentLoader(source, LocalDocumentParser()).load("s3://otro/faq/faq-a-es.md")
    assert source.fetched == []


# --- Parser local -------------------------------------------------------------------------------


def test_html_tables_titles_and_lists_become_markdown() -> None:
    html = (
        "<html><head><title>T</title><style>p{}</style></head><body><nav>menú</nav>"
        "<h1>Comisiones</h1><p>Sobre el importe<br>sin gastos.</p>"
        "<table><tr><th>Nivel</th><th>Comisión</th></tr><tr><td>Oro</td><td>8 | 9 %</td></tr>"
        "</table><ul><li>Uno</li><li>Dos</li></ul><script>x()</script></body></html>"
    )

    markdown, tables = html_to_markdown(html)

    assert tables == 1
    assert markdown == (
        "# Comisiones\n\nSobre el importe sin gastos.\n\n"
        "| Nivel | Comisión |\n|---|---|\n| Oro | 8 \\| 9 % |\n\n- Uno\n\n- Dos"
    )


async def test_local_parser_reads_the_partner_documents_and_rejects_the_pdf() -> None:
    parser = LocalDocumentParser()

    def source(relative: str) -> SourceObject:
        path = DOCUMENTS / relative
        return SourceObject(path.as_uri(), path.read_bytes())

    html = await parser.parse(source("policy/partner-commissions-es.html"))
    markdown = await parser.parse(source("faq/faq-accessibility-en.md"))

    assert html.tables == 1
    assert "| Oro | 10.000 o más | 8 % | Semanal |" in html.markdown
    assert "analítica" not in html.markdown and "Portal de partners" not in html.markdown
    assert markdown.tables == 1
    with pytest.raises(DocumentRejectedError, match="parser gestionado"):
        await parser.parse(source("venue_guide/venue-guide-ribera-es.pdf"))


# --- Orígenes -----------------------------------------------------------------------------------


async def test_local_source_reads_the_sidecar_and_never_leaves_its_root(tmp_path: Path) -> None:
    (tmp_path / "faq").mkdir()
    doc = tmp_path / "faq" / "faq-a-es.md"
    doc.write_text("# A", encoding="utf-8")
    (tmp_path / "faq" / "faq-a-es.md.metadata.json").write_text(
        json.dumps({"language": "es"}), encoding="utf-8"
    )
    outside = tmp_path.parent / "secreto.md"
    source = LocalDocumentSource(tmp_path)

    fetched = await source.fetch(doc.as_uri())

    assert (fetched.data, fetched.metadata) == (b"# A", {"language": "es"})
    assert fetched.content_type == "text/markdown"
    assert not source.accepts(outside.as_uri())
    assert not source.accepts((tmp_path / "faq" / ".." / ".." / "secreto.md").as_uri())
    assert not source.accepts("s3://docs/faq/faq-a-es.md")
    with pytest.raises(DocumentNotFoundError):
        await source.fetch((tmp_path / "faq" / "no-existe.md").as_uri())


class FakeS3:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], dict[str, Any]] = {}

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803 (API de boto3)
        if (Bucket, Key) not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        stored = self.objects[(Bucket, Key)]
        return {**stored, "Body": io.BytesIO(stored["Data"])}


async def test_s3_source_only_reads_its_bucket_and_maps_missing_keys() -> None:
    client = FakeS3()
    client.objects[("docs", "faq/faq-a es.md")] = {
        "Data": b"# A",
        "ContentType": "text/markdown",
        "Metadata": {"language": "es"},
    }
    source = S3DocumentSource(client, "docs")

    fetched = await source.fetch("s3://docs/faq/faq-a%20es.md")

    assert (fetched.data, fetched.metadata) == (b"# A", {"language": "es"})
    assert not source.accepts("s3://otro/faq/faq-a.md")
    with pytest.raises(DocumentNotFoundError):
        await source.fetch("s3://docs/faq/no-existe.md")


class FakeBlob:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.content_type = "application/pdf"
        self.metadata = {"language": "es"}

    def download_as_bytes(self) -> bytes:
        return self.data


class FakeBucket:
    name = "docs"

    def __init__(self) -> None:
        self.blobs = {"public/faq/faq-a-es.pdf": FakeBlob(b"%PDF")}

    def get_blob(self, name: str) -> FakeBlob | None:
        return self.blobs.get(name)


async def test_gcs_source_reads_object_and_metadata() -> None:
    source = GcsDocumentSource(FakeBucket())

    fetched = await source.fetch("gs://docs/public/faq/faq-a-es.pdf")

    assert (fetched.data, fetched.content_type) == (b"%PDF", "application/pdf")
    assert fetched.metadata == {"language": "es"}
    assert not source.accepts("gs://otro/public/faq/faq-a-es.pdf")
    with pytest.raises(DocumentNotFoundError):
        await source.fetch("gs://docs/public/faq/no-existe.pdf")


async def test_routing_source_picks_by_uri_and_rejects_what_nobody_accepts() -> None:
    router = RoutingDocumentSource(
        [GcsDocumentSource(FakeBucket()), S3DocumentSource(FakeS3(), "d")]
    )

    assert (await router.fetch("gs://docs/public/faq/faq-a-es.pdf")).data == b"%PDF"
    with pytest.raises(DocumentRejectedError):
        await router.fetch("https://evil.example/faq/faq-a-es.pdf")
