"""Comprobaciones de espera de `scripts/rehydrate.py` (14 A.10): salen con 0 cuando se cumplen.

Uso:
    uv run python scripts/rehydrate_checks.py search-count --min 100
    uv run python scripts/rehydrate_checks.py queue-empty --namespace sb-... --queue <cola>

- `search-count`: documentos del índice de AI Search (`AZURE_SEARCH__ENDPOINT`,
  `AZURE_SEARCH__INDEX_NAME`) con Entra ID.
- `queue-empty`: mensajes activos de una cola de Service Bus por ARM (`az`, perfil aislado).

Solo lectura y coste 0. Imprime solo números, nunca IDs ni claves.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys

SEARCH_API = "2024-07-01"


def search_count() -> int:
    import httpx
    from azure.identity import AzureCliCredential

    endpoint = os.environ["AZURE_SEARCH__ENDPOINT"].rstrip("/")
    index = os.environ["AZURE_SEARCH__INDEX_NAME"]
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
    queue = commands.add_parser("queue-empty")
    queue.add_argument("--resource-group", default="rg-genaipocs-dev")
    queue.add_argument("--namespace", required=True)
    queue.add_argument("--queue", required=True)
    args = parser.parse_args(argv)

    if args.command == "search-count":
        count = search_count()
        print(f"documentos en el índice: {count} (mínimo {args.min})")
        return 0 if count >= args.min else 1
    active = queue_active(args.resource_group, args.namespace, args.queue)
    print(f"mensajes activos en {args.queue}: {active}")
    return 0 if active == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
