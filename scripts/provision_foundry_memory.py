"""Memoria de Foundry (pasada 7.P2): crea el almacén de preferencias del agente.

El almacén no es un recurso de ARM (no hay Terraform): se crea con la API de datos del proyecto
(`POST {proyecto}/memory_stores`). Sus opciones (extracción, TTL) solo se fijan al crearlo; si el
almacén ya existe y difiere, el script lo dice y no lo toca.

Uso:
    uv run python scripts/provision_foundry_memory.py                 # dry-run: imprime el cuerpo
    uv run python scripts/provision_foundry_memory.py --apply         # crea el almacén (nube)
    uv run python scripts/provision_foundry_memory.py --forget cus_1  # dry-run del borrado
    uv run python scripts/provision_foundry_memory.py --forget cus_1 --apply

Requiere `FOUNDRY_IQ__PROJECT_ENDPOINT`, el rol *Foundry User* en el proyecto y, para el
proyecto, *Cognitive Services OpenAI User* en la cuenta (`foundry_memory_enabled`, Terraform).
"""

from __future__ import annotations

import argparse
import asyncio
import json

from genaipocs_core.adapters.foundry_memory import (
    forget_customer,
    memory_store_definition,
    open_memory_stores,
    sync_memory_store,
)
from genaipocs_core.config import Settings, get_settings


async def apply(settings: Settings) -> None:
    body = memory_store_definition(settings)
    async with open_memory_stores(settings) as stores:
        drift = await sync_memory_store(stores, body)
    if not drift:
        print(f"Almacén {body['name']} listo (creado o ya igual).")
        return
    print(f"El almacén {body['name']} ya existe y difiere (las opciones solo se fijan al crearlo):")
    for line in drift:
        print(f"  {line}")
    raise SystemExit(1)


async def forget(settings: Settings, customer_id: str) -> None:
    store = settings.foundry_memory.store
    async with open_memory_stores(settings) as stores:
        await forget_customer(stores, store, customer_id)
    print(f"Memorias de {customer_id} borradas de {store}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="Ejecuta en la nube (con coste)")
    parser.add_argument("--forget", metavar="CLIENTE", help="Borra las memorias de un cliente")
    args = parser.parse_args()
    settings = get_settings()

    if args.forget:
        if not args.apply:
            store = settings.foundry_memory.store
            print(f"Dry-run: se borraría el scope {args.forget} de {store} (añade --apply).")
            return
        asyncio.run(forget(settings, args.forget))
        return
    if not args.apply:
        print(json.dumps(memory_store_definition(settings), indent=2, ensure_ascii=False))
        return
    asyncio.run(apply(settings))


if __name__ == "__main__":
    main()
