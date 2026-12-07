"""Productor: publica un mensaje por documento del corpus (o borrados, o un mensaje venenoso).

Uso:
    uv run python -m indexer.producer                         # todo el corpus
    uv run python -m indexer.producer --limit 10
    uv run python -m indexer.producer --delete faq-madrid-es
    uv run python -m indexer.producer --poison                # demo de la DLQ
    uv run python -m indexer.producer --uri s3://<bucket>/faq/faq-madrid-es.pdf   # claim-check
    uv run python -m indexer.producer --documents data/documents  # claim-check de una carpeta
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Iterator
from pathlib import Path

from genaipocs_core.adapters.document_sources import SIDECAR_SUFFIX
from genaipocs_core.config import get_settings
from indexer.messages import DocumentPayload, IndexingCommand
from indexer.messaging import open_bus
from indexer.settings import IndexerSettings

DEFAULT_SOURCE = Path("data/synthetic/knowledge/documents.jsonl")


def read_corpus(path: Path) -> Iterator[DocumentPayload]:
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                yield DocumentPayload.model_validate_json(line)


def local_uris(root: Path) -> list[str]:
    """`file://` de cada documento de `<root>/<doc_type>/` (los sidecars no son documentos)."""
    files = sorted(
        p for p in root.glob("*/*") if p.is_file() and not p.name.endswith(SIDECAR_SUFFIX)
    )
    return [p.resolve().as_uri() for p in files]


def build_commands(args: argparse.Namespace) -> list[IndexingCommand]:
    if args.delete:
        return [IndexingCommand.delete(doc_id) for doc_id in args.delete]
    if args.uri or args.documents:
        uris = list(args.uri or []) + (local_uris(args.documents) if args.documents else [])
        return [IndexingCommand.upsert_from(uri) for uri in uris[: args.limit]]
    documents = list(read_corpus(args.source))
    return [IndexingCommand.upsert(doc) for doc in documents[: args.limit]]


async def publish(args: argparse.Namespace) -> None:
    config = IndexerSettings()
    async with open_bus(get_settings(), config) as bus:
        if args.poison:
            # JSON válido pero contrato inválido (upsert sin documento): error permanente.
            await bus.publish(config.topic, {"action": "upsert", "document_id": "poison"})
            print(f"Mensaje venenoso publicado en '{config.topic}' ({config.broker}).")
            return
        commands = build_commands(args)
        for command in commands:
            await bus.publish(config.topic, command.model_dump(mode="json"))
        print(f"{len(commands)} mensajes publicados en '{config.topic}' ({config.broker}).")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--delete", nargs="+", metavar="DOCUMENT_ID")
    parser.add_argument("--poison", action="store_true")
    parser.add_argument("--uri", nargs="+", metavar="SOURCE_URI", help="Claim-check por ruta")
    parser.add_argument("--documents", type=Path, help="Claim-check de cada fichero de la carpeta")
    asyncio.run(publish(parser.parse_args()))


if __name__ == "__main__":
    main()
