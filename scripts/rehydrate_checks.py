"""Comprobaciones de espera de `scripts/rehydrate.py` (14 A.10): salen con 0 cuando se cumplen.

Uso:
    uv run python scripts/rehydrate_checks.py search-count --min 100
    uv run python scripts/rehydrate_checks.py queue-empty --queue <cola> [--namespace sb-...]
    uv run python scripts/rehydrate_checks.py pgvector-count --min 100

- `search-count`: documentos del índice de AI Search (`AZURE_SEARCH__ENDPOINT`,
  `AZURE_SEARCH__INDEX_NAME`) con Entra ID.
- `queue-empty`: mensajes activos de una cola de Service Bus por ARM (`az`, perfil aislado). Sin
  `--namespace`, el de `SERVICE_BUS__FULLY_QUALIFIED_NAMESPACE`. Solo cuenta los activos: los
  que un worker tiene bloqueados no salen, y una cola vacía no garantiza que todo esté escrito.
- `pgvector-count`: fragmentos de `knowledge_chunks` en el PostgreSQL del entorno (`POSTGRES__*`).
  La espera de pgvector la necesita además de la cola vacía (14 A.10, medido el 13-12-2026).

La configuración sale de `Settings` (14 A.11): con `APP_CONFIG__ENDPOINT`, de App Configuration.

Solo lectura y coste 0. Imprime solo números, nunca IDs ni claves.
"""

from __future__ import annotations

import argparse
import subprocess
import sys

from genaipocs_core.config import get_settings

SEARCH_API = "2024-07-01"


def search_count() -> int:
    import httpx
    from azure.identity import AzureCliCredential

    settings = get_settings().azure_search
    endpoint = settings.endpoint.rstrip("/")
    index = settings.index_name
    token = AzureCliCredential().get_token("https://search.azure.com/.default").token
    response = httpx.get(
        f"{endpoint}/indexes/{index}/docs/$count?api-version={SEARCH_API}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
    )
    if response.status_code == 404:
        return 0
    response.raise_for_status()
    return int(response.text.strip().lstrip("﻿"))


def pgvector_count() -> int:
    import asyncio

    from sqlalchemy import text

    from genaipocs_core.adapters.postgres import create_engine

    async def count() -> int:
        engine = create_engine(get_settings().postgres, application_name="rehydrate-checks")
        try:
            async with engine.connect() as connection:
                rows = await connection.scalar(text("SELECT count(*) FROM knowledge_chunks"))
                return int(rows or 0)
        finally:
            await engine.dispose()

    return asyncio.run(count())


def queue_active(resource_group: str, namespace: str, queue: str) -> int:
    az = "az.cmd" if sys.platform == "win32" else "az"
    result = subprocess.run(
        [
            az,
            "servicebus",
            "queue",
            "show",
            "-g",
            resource_group,
            "--namespace-name",
            namespace,
            "-n",
            queue,
            "--query",
            "countDetails.activeMessageCount",
            "-o",
            "tsv",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return int(result.stdout.strip() or 0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    search = commands.add_parser("search-count")
    search.add_argument("--min", type=int, required=True)
    pgvector = commands.add_parser("pgvector-count")
    pgvector.add_argument("--min", type=int, required=True)
    queue = commands.add_parser("queue-empty")
    queue.add_argument("--resource-group", default="rg-genaipocs-dev")
    queue.add_argument("--namespace", default="")
    queue.add_argument("--queue", required=True)
    args = parser.parse_args(argv)

    if args.command == "search-count":
        count = search_count()
        print(f"documentos en el índice: {count} (mínimo {args.min})")
        return 0 if count >= args.min else 1
    if args.command == "pgvector-count":
        count = pgvector_count()
        print(f"fragmentos en pgvector: {count} (mínimo {args.min})")
        return 0 if count >= args.min else 1
    namespace = args.namespace or get_settings().service_bus.fully_qualified_namespace.split(".")[0]
    active = queue_active(args.resource_group, namespace, args.queue)
    print(f"mensajes activos en {args.queue}: {active}")
    return 0 if active == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
