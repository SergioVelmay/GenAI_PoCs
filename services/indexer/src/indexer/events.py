"""Eventos "documento publicado" (3.P4): avisos de almacenamiento → comandos `sync` por referencia.

El partner sube o borra un fichero en el bucket y la nube avisa; nadie publica un
`IndexingCommand` a mano. Tres formas de aviso, un solo comando:

| Nube  | Aviso                                | Llega por   | Ruta del objeto             |
|-------|--------------------------------------|-------------|-----------------------------|
| Azure | Event Grid `Microsoft.Storage.Blob*` | Service Bus | `data.url`                  |
| AWS   | EventBridge `Object Created/Deleted` | SQS         | `detail.bucket/object.key`  |
| GCP   | Notificación de Cloud Storage        | Pub/Sub     | `bucket` + `name` (JSON_API) |

**El aviso no dice qué hacer, solo dónde mirar.** Altas, cambios y borrados se traducen al
mismo `sync`: el worker descarga el objeto y, si existe, lo indexa; si ya no existe, lo retira.
Así el resultado es el estado del bucket al procesar, aunque los avisos lleguen desordenados o
repetidos (entrega *at-least-once* en las tres nubes), y la sobrescritura de Cloud Storage
(un `OBJECT_FINALIZE` más un `OBJECT_DELETE` de la generación anterior) no borra nada.

Lo que no es un documento (carpetas, sidecars de metadatos, eventos de otro tipo) se ignora; una
ruta de documento con un nombre inválido va a la DLQ para que alguien la vea.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

from indexer.messages import IndexingCommand

# Event Grid: altas y borrados de blobs (el resto de tipos, como BlobTierChanged, se ignoran).
AZURE_BLOB_EVENTS = frozenset({"Microsoft.Storage.BlobCreated", "Microsoft.Storage.BlobDeleted"})
# EventBridge: el bucket tiene que tener activadas las notificaciones a EventBridge.
AWS_S3_EVENTS = frozenset({"Object Created", "Object Deleted"})
GCS_OBJECT_KIND = "storage#object"
# El sidecar local (`<doc>.metadata.json`) no es un documento: en la nube van como metadatos.
SIDECAR_SUFFIX = ".metadata.json"


class UnknownEventError(ValueError):
    """Un aviso de almacenamiento al que le falta lo imprescindible (bucket, clave o URL)."""


def is_storage_event(payload: Mapping[str, Any]) -> bool:
    return (
        "specversion" in payload  # CloudEvents (Event Grid con esquema CloudEvents 1.0)
        or "eventType" in payload  # Esquema propio de Event Grid
        or payload.get("source") == "aws.s3"
        or payload.get("kind") == GCS_OBJECT_KIND
    )


def storage_event_uri(payload: Mapping[str, Any]) -> str | None:
    """La ruta del objeto del aviso, o `None` si el aviso no es de un documento."""
    if "specversion" in payload or "eventType" in payload:
        event_type = payload.get("type") or payload.get("eventType")
        if event_type not in AZURE_BLOB_EVENTS:
            return None
        url = _required(payload.get("data"), "url")
        return url if _is_document(url) else None
    if payload.get("source") == "aws.s3":
        if payload.get("detail-type") not in AWS_S3_EVENTS:
            return None
        detail = payload.get("detail")
        bucket = _required(_mapping(detail, "bucket"), "name")
        key = _required(_mapping(detail, "object"), "key")
        # La clave llega sin codificar; el origen S3 decodifica la ruta (`unquote`).
        return f"s3://{bucket}/{quote(key)}" if _is_document(key) else None
    if payload.get("kind") == GCS_OBJECT_KIND:
        bucket, name = _required(payload, "bucket"), _required(payload, "name")
        return f"gs://{bucket}/{quote(name)}" if _is_document(name) else None
    raise UnknownEventError("No es un aviso de almacenamiento conocido.")


def storage_event_command(payload: Mapping[str, Any]) -> IndexingCommand | None:
    uri = storage_event_uri(payload)
    return None if uri is None else IndexingCommand.sync_from(uri)


def _is_document(path: str) -> bool:
    return not path.endswith("/") and not path.endswith(SIDECAR_SUFFIX)


def _mapping(value: object, key: str) -> object:
    return value.get(key) if isinstance(value, Mapping) else None


def _required(value: object, key: str) -> str:
    field = _mapping(value, key)
    if not isinstance(field, str) or not field:
        raise UnknownEventError(f"Aviso de almacenamiento sin '{key}'.")
    return field
