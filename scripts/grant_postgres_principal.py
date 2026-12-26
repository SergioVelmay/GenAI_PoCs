"""Alta de una identidad gestionada como rol de solo lectura en Flexible Server (14 B.8a).

El servidor solo admite Entra ID: la identidad de un servicio (la del retrieval en Container Apps)
entra con un rol creado por `pgaadauth_create_principal_with_oid`, que solo puede ejecutar un
administrador de Entra del servidor conectado a la base `postgres`. Terraform no ejecuta SQL: este
script lo hace después del `apply`, con el rol y el object ID del output `retrieval_pg_principal`.

Uso (`POSTGRES__*` del administrador, como en las migraciones):
    uv run python scripts/grant_postgres_principal.py --role ca-rtvpg-... --object-id <guid>
    uv run python scripts/grant_postgres_principal.py ... --apply

Sin `--apply`, imprime el SQL. Idempotente: no recrea un rol que existe y los GRANT se repiten sin
efecto. Solo lectura: `CONNECT`, `USAGE` en `public` y `SELECT` en sus tablas (el retrieval no
escribe; la ingesta la hace el indexer con otra identidad).
"""

from __future__ import annotations

import argparse
import asyncio
import re

from sqlalchemy import text

from genaipocs_core.adapters.postgres import create_engine
from genaipocs_core.config import PostgresSettings, get_settings

# Nombres de Container Apps y GUID de Entra: así se pueden citar sin riesgo de inyección.
ROLE_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
GUID_PATTERN = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
DATABASE_PATTERN = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
ADMIN_DATABASE = "postgres"


def validate(role: str, object_id: str, database: str) -> None:
    if not ROLE_PATTERN.fullmatch(role):
        raise ValueError(f"Rol no válido: {role!r} (minúsculas, cifras y guiones)")
    if not GUID_PATTERN.fullmatch(object_id):
        raise ValueError("El object ID tiene que ser un GUID en minúsculas")
    if not DATABASE_PATTERN.fullmatch(database):
        raise ValueError(f"Base de datos no válida: {database!r}")


def principal_statement(role: str, object_id: str) -> str:
    """En la base `postgres`: crea el rol de Entra del servicio si no existe."""
    return (
        f"SELECT pgaadauth_create_principal_with_oid('{role}', '{object_id}', 'service', "
        f"false, false) WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}')"
    )


def grant_statements(role: str, database: str) -> list[str]:
    """En la base de la aplicación: solo lectura."""
    return [
        f'GRANT CONNECT ON DATABASE "{database}" TO "{role}"',
        f'GRANT USAGE ON SCHEMA public TO "{role}"',
        f'GRANT SELECT ON ALL TABLES IN SCHEMA public TO "{role}"',
    ]


async def run(settings: PostgresSettings, role: str, object_id: str) -> None:
    targets = [
        (
            settings.model_copy(update={"database": ADMIN_DATABASE}),
            [principal_statement(role, object_id)],
        ),
        (settings, grant_statements(role, settings.database)),
    ]
    for target, statements in targets:
        engine = create_engine(target, application_name="grant-postgres-principal")
        try:
            async with engine.begin() as connection:
                for statement in statements:
                    print(f"[{target.database}] > {statement}")
                    await connection.execute(text(statement))
        finally:
            await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--role", required=True, help="Rol (output retrieval_pg_principal.role)")
    parser.add_argument("--object-id", required=True, help="Object ID de la identidad gestionada")
    parser.add_argument("--apply", action="store_true", help="Ejecuta el SQL (sin él, dry-run).")
    args = parser.parse_args()

    settings = get_settings().postgres
    try:
        validate(args.role, args.object_id, settings.database)
    except ValueError as error:
        parser.error(str(error))
    if args.apply:
        asyncio.run(run(settings, args.role, args.object_id))
        print(f"Rol {args.role} con lectura en {settings.database}.")
        return
    print(f"-- dry-run. En la base {ADMIN_DATABASE}:")
    print(f"{principal_statement(args.role, args.object_id)};")
    print(f"-- En la base {settings.database}:")
    for statement in grant_statements(args.role, settings.database):
        print(f"{statement};")


if __name__ == "__main__":
    main()
