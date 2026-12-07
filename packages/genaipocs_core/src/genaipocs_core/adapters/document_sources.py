"""Orígenes de documentos para el *claim-check* (pasada 3.P): disco local, S3, Blob y Cloud Storage.

Cada origen solo acepta rutas de **su** bucket, contenedor o carpeta: el mensaje viene de una cola
y una ruta ajena (`s3://otro-bucket/...`, `file:///etc/...`) se rechaza antes de descargar nada.
En la nube, además, el rol del worker solo puede leer ese bucket.

- Local: `file:///.../data/documents/faq/x.md` + sidecar `x.md.metadata.json` (como la KB de
  Bedrock).
- S3: `s3://<bucket>/<clave>` + `x-amz-meta-*` (el SDK los da sin prefijo y en minúsculas).
- Blob: `https://<cuenta>.blob.core.windows.net/<contenedor>/<blob>` (la `url` del evento de Event
  Grid) + metadatos del blob.
- Cloud Storage: `gs://<bucket>/<objeto>` + `metadata` del objeto.
"""

from __future__ import annotations

import asyncio
import json
import mimetypes
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname

from genaipocs_core.ports import (
    DocumentNotFoundError,
    DocumentRejectedError,
    DocumentSourcePort,
    SourceObject,
)

if TYPE_CHECKING:
    from azure.storage.blob.aio import ContainerClient

    from genaipocs_core.config import DocumentsSettings, GcpSettings

SIDECAR_SUFFIX = ".metadata.json"


def _guess_type(name: str) -> str:
    return mimetypes.guess_type(name)[0] or ""


class LocalDocumentSource:
    """Lee de una carpeta raíz (`DOCUMENTS__LOCAL_ROOT`); nada fuera de ella."""

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    def _path(self, uri: str) -> Path | None:
        parts = urlsplit(uri)
        if parts.scheme != "file":
            return None
        path = Path(url2pathname(parts.path)).resolve()
        return path if path.is_relative_to(self._root) else None

    def accepts(self, uri: str) -> bool:
        return self._path(uri) is not None

    async def fetch(self, uri: str) -> SourceObject:
        path = self._path(uri)
        if path is None:
            raise DocumentRejectedError(f"Fuera de {self._root}: {uri}")
        if not path.is_file():
            raise DocumentNotFoundError(uri)
        data = await asyncio.to_thread(path.read_bytes)
        sidecar = path.with_name(path.name + SIDECAR_SUFFIX)
        metadata: dict[str, str] = {}
        if sidecar.is_file():
            raw = json.loads(await asyncio.to_thread(sidecar.read_text, encoding="utf-8"))
            metadata = {str(k): str(v) for k, v in raw.items()}
        return SourceObject(uri, data, _guess_type(path.name), metadata)


class S3DocumentSource:
    def __init__(self, client: Any, bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    @classmethod
    def from_settings(cls, settings: DocumentsSettings) -> Self:
        import boto3

        session = boto3.Session(
            profile_name=settings.aws_profile or None, region_name=settings.aws_region
        )
        return cls(session.client("s3"), settings.s3_bucket)

    def _key(self, uri: str) -> str | None:
        parts = urlsplit(uri)
        if parts.scheme != "s3" or parts.netloc != self._bucket:
            return None
        return unquote(parts.path.lstrip("/")) or None

    def accepts(self, uri: str) -> bool:
        return self._key(uri) is not None

    async def fetch(self, uri: str) -> SourceObject:
        from botocore.exceptions import ClientError

        key = self._key(uri)
        if key is None:
            raise DocumentRejectedError(f"No es del bucket {self._bucket}: {uri}")
        try:
            response = await asyncio.to_thread(
                self._client.get_object, Bucket=self._bucket, Key=key
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
                raise DocumentNotFoundError(uri) from exc
            raise
        body = response["Body"]
        try:
            data = await asyncio.to_thread(body.read)
        finally:
            body.close()
        return SourceObject(
            uri, data, response.get("ContentType", ""), dict(response.get("Metadata", {}))
        )


class BlobDocumentSource:
    def __init__(self, container: ContainerClient) -> None:
        self._container = container
        # `container.url` ya trae la cuenta de Azurite delante (`.../devstoreaccount1/<c>`).
        self._prefix = container.url.rstrip("/") + "/"

    @classmethod
    def from_settings(cls, settings: DocumentsSettings) -> Self:
        from azure.storage.blob.aio import ContainerClient

        if settings.blob_connection_string is not None:  # Solo Azurite (clave pública y fija).
            return cls(
                ContainerClient.from_connection_string(
                    settings.blob_connection_string.get_secret_value(), settings.blob_container
                )
            )
        from azure.identity.aio import DefaultAzureCredential

        url = f"{settings.blob_account_url.rstrip('/')}/{settings.blob_container}"
        return cls(ContainerClient.from_container_url(url, credential=DefaultAzureCredential()))

    def _name(self, uri: str) -> str | None:
        if not uri.startswith(self._prefix):
            return None
        return unquote(uri.removeprefix(self._prefix)) or None

    def accepts(self, uri: str) -> bool:
        return self._name(uri) is not None

    async def fetch(self, uri: str) -> SourceObject:
        from azure.core.exceptions import ResourceNotFoundError

        name = self._name(uri)
        if name is None:
            raise DocumentRejectedError(f"No es del contenedor {self._prefix}: {uri}")
        try:
            downloader = await self._container.get_blob_client(name).download_blob()
            data = await downloader.readall()
        except ResourceNotFoundError as exc:
            raise DocumentNotFoundError(uri) from exc
        properties = downloader.properties
        return SourceObject(
            uri,
            data,
            properties.content_settings.content_type or "",
            dict(properties.metadata or {}),
        )

    async def close(self) -> None:
        await self._container.close()
        credential = getattr(self._container, "credential", None)
        close = getattr(credential, "close", None)
        if close is not None:
            await close()


class GcsDocumentSource:
    def __init__(self, bucket: Any) -> None:
        self._bucket = bucket

    @classmethod
    def from_settings(cls, settings: DocumentsSettings, gcp: GcpSettings) -> Self:
        from google.cloud import storage

        from genaipocs_core.adapters.gcp_auth import gcp_credentials

        # `google-cloud-storage` no anota el constructor ni `bucket`.
        client = storage.Client(project=gcp.project, credentials=gcp_credentials(gcp))  # type: ignore[no-untyped-call]
        return cls(client.bucket(settings.gcs_bucket))  # type: ignore[no-untyped-call]

    def _name(self, uri: str) -> str | None:
        parts = urlsplit(uri)
        if parts.scheme != "gs" or parts.netloc != self._bucket.name:
            return None
        return unquote(parts.path.lstrip("/")) or None

    def accepts(self, uri: str) -> bool:
        return self._name(uri) is not None

    async def fetch(self, uri: str) -> SourceObject:
        from google.api_core.exceptions import NotFound

        name = self._name(uri)
        if name is None:
            raise DocumentRejectedError(f"No es del bucket {self._bucket.name}: {uri}")
        blob = await asyncio.to_thread(self._bucket.get_blob, name)
        if blob is None:
            raise DocumentNotFoundError(uri)
        try:
            data = await asyncio.to_thread(blob.download_as_bytes)
        except NotFound as exc:  # Borrado entre la lectura de metadatos y la descarga.
            raise DocumentNotFoundError(uri) from exc
        return SourceObject(uri, data, blob.content_type or "", dict(blob.metadata or {}))


class RoutingDocumentSource:
    """Elige el origen por la URI: el worker puede leer de varios a la vez (local y una nube)."""

    def __init__(self, sources: Sequence[DocumentSourcePort]) -> None:
        self._sources = tuple(sources)

    def _route(self, uri: str) -> DocumentSourcePort | None:
        return next((s for s in self._sources if s.accepts(uri)), None)

    def accepts(self, uri: str) -> bool:
        return self._route(uri) is not None

    async def fetch(self, uri: str) -> SourceObject:
        source = self._route(uri)
        if source is None:
            raise DocumentRejectedError(f"Ningún origen configurado acepta {uri}")
        return await source.fetch(uri)

    async def close(self) -> None:
        for source in self._sources:
            close = getattr(source, "close", None)
            if close is not None:
                await close()


def build_document_source(settings: DocumentsSettings, gcp: GcpSettings) -> RoutingDocumentSource:
    """Local siempre; cada nube, solo si su bucket o contenedor está configurado."""
    sources: list[DocumentSourcePort] = [LocalDocumentSource(settings.local_root)]
    if settings.s3_bucket:
        sources.append(S3DocumentSource.from_settings(settings))
    if settings.blob_account_url or settings.blob_connection_string is not None:
        sources.append(BlobDocumentSource.from_settings(settings))
    if settings.gcs_bucket:
        sources.append(GcsDocumentSource.from_settings(settings, gcp))
    return RoutingDocumentSource(sources)
