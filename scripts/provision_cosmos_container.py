"""Crea la base de datos y el contenedor de Cosmos DB del carril B en el emulador (4.P4).

En Azure los crea Terraform (4.P5): con Entra ID, el rol de datos de Cosmos DB lee y escribe
ítems pero no crea contenedores (eso es del plano de control). Este script solo aplica contra el
emulador vNext (`COSMOS__EMULATOR=true`), que guarda los datos en memoria: tras cada arranque, el
contenedor es nuevo y se olvida el ledger de `<índice>@cosmos` para que el worker reindexe.

Las políticas salen de `container_definition` (única fuente): `--write` las vuelca en
`infra/terraform/azure/cosmos_container.json`, que lee el `azapi_resource` del contenedor. Un test
comprueba que el fichero no se queda atrás.

Uso:
    uv run python scripts/provision_cosmos_container.py            # dry-run: las políticas
    uv run python scripts/provision_cosmos_container.py --write    # regenera el JSON de Terraform
    uv run python scripts/provision_cosmos_container.py --apply    # crea en el emulador
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from genaipocs_core.adapters.cosmos import container_definition
from genaipocs_core.adapters.postgres import EMBEDDING_DIMENSIONS
from genaipocs_core.config import get_settings

TERRAFORM_JSON = Path(__file__).resolve().parents[1] / "infra/terraform/azure/cosmos_container.json"


def rendered() -> str:
    """El JSON que lee Terraform: estable (claves ordenadas) y en ASCII."""
    return json.dumps(container_definition(EMBEDDING_DIMENSIONS), indent=2, sort_keys=True) + "\n"


async def forget_ledger() -> int:
    from genaipocs_core.adapters.postgres import (
        PostgresIngestionLedger,
        create_engine,
        create_session_factory,
    )
    from indexer.bootstrap import cloud_ledger_index
    from indexer.settings import IndexerSettings

    engine = create_engine(get_settings().postgres, application_name="provision_cosmos_container")
    try:
        ledger = PostgresIngestionLedger(create_session_factory(engine))
        return await ledger.forget_index(cloud_ledger_index(IndexerSettings().index_name, "cosmos"))
    finally:
        await engine.dispose()


async def apply() -> None:
    from azure.cosmos import PartitionKey
    from azure.cosmos.exceptions import CosmosResourceNotFoundError

    from genaipocs_core.adapters.cosmos import cosmos_client

    settings = get_settings().cosmos
    if not settings.emulator:
        raise SystemExit(
            "Solo para el emulador (COSMOS__EMULATOR=true); en Azure, Terraform (4.P5)."
        )
    definition = container_definition(EMBEDDING_DIMENSIONS)
    client, _ = cosmos_client(settings)
    async with client:
        database = await client.create_database_if_not_exists(settings.database)
        container = database.get_container_client(settings.container)
        try:
            await container.read()
            print(f"El contenedor '{settings.container}' ya existe: no se toca.")
            return
        except CosmosResourceNotFoundError:
            pass
        await database.create_container(
            settings.container,
            PartitionKey(definition["partition_key"]),
            indexing_policy=definition["indexing_policy"],
            vector_embedding_policy=definition["vector_embedding_policy"],
            full_text_policy=definition["full_text_policy"],
        )
    print(f"Contenedor '{settings.database}/{settings.container}' creado.")
    forgotten = await forget_ledger()
    print(f"Contenedor nuevo: {forgotten} entradas del ledger olvidadas (se reindexarán).")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--apply", action="store_true")
    action.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if args.apply:
        asyncio.run(apply())
        return
    if args.write:
        TERRAFORM_JSON.write_text(rendered(), encoding="utf-8", newline="\n")
        print(f"Escrito {TERRAFORM_JSON.relative_to(Path.cwd())}")
        return
    print(rendered(), end="")


if __name__ == "__main__":
    main()
