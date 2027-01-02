"""Permisos de mínimo privilegio en AlloyDB, uno por servicio de Cloud Run (fase 15.6).

Terraform da de alta cada cuenta de servicio como usuario IAM de AlloyDB, pero sin ningún permiso:
no ejecuta SQL. Este script va después del `apply` y de las migraciones, y da a cada una solo las
tablas que usan sus consultas. Equivale a `grant_aurora_iam_users.py` en AWS (fase 13.7) y a
`grant_postgres_principal.py` en Azure (14 B.8); aquí no crea el rol, porque ya existe.

Uso (`POSTGRES__*` del administrador: tu correo, con POSTGRES__AUTH=gcp):
    uv run python scripts/grant_alloydb_users.py --service ticketing --user <ticketing.db_user>
    uv run python scripts/grant_alloydb_users.py --service ticketing --user ... --apply

El usuario sale de `terraform output ticketing`. Idempotente: los GRANT se repiten sin efecto. De
uno en uno: en paralelo, PostgreSQL falla con "tuple concurrently updated" (visto en la 14 B).
"""

from __future__ import annotations

import argparse
import asyncio
import re
from collections.abc import Mapping, Sequence

from sqlalchemy import text

from genaipocs_core.adapters.postgres import create_engine
from genaipocs_core.config import PostgresSettings, get_settings

# Una cuenta de servicio sin `.gserviceaccount.com`: se puede citar sin riesgo de inyección.
USER_PATTERN = re.compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]@[a-z][a-z0-9-]{4,28}[a-z0-9]\.iam$")
DATABASE_PATTERN = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
SERVICE_GRANTS: Mapping[str, tuple[str, ...]] = {
    # Lo que hacen los repositorios de `adapters/postgres/repositories.py`: lee el catálogo, los
    # clientes y los pedidos, inserta pedidos y reembolsos, y de lo que ya existe solo cambia el
    # estado del pedido y el aforo de la sesión. Sin borrar y sin el resto de tablas.
    "ticketing": (
        "SELECT ON venues, events, sessions, customers, orders, refunds",
        "INSERT ON orders, refunds",
        # `FOR UPDATE` en `orders` necesita UPDATE en alguna columna: basta con la del estado.
        "UPDATE (status) ON orders",
        "UPDATE (available) ON sessions",
    ),
}


def statements(service: str, user: str, database: str) -> list[str]:
    if not USER_PATTERN.fullmatch(user):
        raise ValueError(
            f"Usuario no válido: {user!r} (cuenta de servicio sin .gserviceaccount.com)"
        )
    if not DATABASE_PATTERN.fullmatch(database):
        raise ValueError(f"Base de datos no válida: {database!r}")
    return [
        f'GRANT CONNECT ON DATABASE "{database}" TO "{user}"',
        f'GRANT USAGE ON SCHEMA public TO "{user}"',
        *(f'GRANT {grant} TO "{user}"' for grant in SERVICE_GRANTS[service]),
    ]


async def apply(settings: PostgresSettings, sql: Sequence[str]) -> None:
    engine = create_engine(settings, application_name="grant-alloydb-users")
    try:
        async with engine.begin() as connection:
            for statement in sql:
                await connection.execute(text(statement))
    finally:
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Permisos de AlloyDB para un servicio")
    parser.add_argument("--service", choices=sorted(SERVICE_GRANTS), required=True)
    parser.add_argument("--user", required=True, help="Usuario IAM: <cuenta>@<proyecto>.iam")
    parser.add_argument("--apply", action="store_true", help="Ejecuta el SQL (sin él, dry-run).")
    args = parser.parse_args(argv)

    settings = get_settings().postgres
    try:
        sql = statements(args.service, args.user, settings.database)
    except ValueError as error:
        parser.error(str(error))
    for statement in sql:
        print(f"> {statement}")
    if not args.apply:
        print("Dry-run: nada ejecutado. Con --apply se ejecuta.")
        return
    asyncio.run(apply(settings, sql))
    print(f"Permisos de {args.service} al día en {settings.database}.")


if __name__ == "__main__":
    main()
