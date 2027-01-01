"""Alta de una identidad gestionada como rol de mínimo privilegio en Flexible Server (14 B.8).

El servidor solo admite Entra ID: la identidad de un servicio (la del retrieval en Container Apps)
entra con un rol creado por `pgaadauth_create_principal_with_oid`, que solo puede ejecutar un
administrador de Entra del servidor conectado a la base `postgres`. Terraform no ejecuta SQL: este
script lo hace después del `apply`, con el nombre de la aplicación (que es el de su identidad).

Uso (`POSTGRES__*` del administrador, como en las migraciones):
    uv run python scripts/grant_postgres_principal.py --app ca-rtvpg-... --resource-group rg-...
    uv run python scripts/grant_postgres_principal.py ... --apply

Antes de nada comprueba que `AZURE_CONFIG_DIR` es un perfil aislado de este repo y que tiene sesión
(`az account show`); el object ID lo lee de Azure y no lo imprime. Sin `--apply`, imprime el SQL.
Idempotente: no recrea un rol que existe y los GRANT se repiten sin efecto. Perfiles (`--profile`):
- `read` (por defecto): `SELECT` en las tablas de `public`. El retrieval no escribe; la ingesta la
  hace el indexer con otra identidad.
- `ticketing` (14 B.8b): solo las tablas de ticketing_api. Lee catálogo, clientes (la compra
  comprueba que existe) y pedidos, inserta pedidos y reembolsos, y de las filas que ya existen
  solo cambia el estado del pedido y el aforo de la sesión. Sin borrar y sin el resto de tablas.
- `triage`, `cases` y `specialist` (agentes de la 14 B): el worker de triaje crea y cambia casos, y
  publica el outbox; el de casos, además, decide las aprobaciones; los especialistas A2A solo piden
  aprobaciones y no pueden decidirlas. Ninguno ve clientes ni pedidos: eso va por ticketing_api.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Literal, get_args

from sqlalchemy import text

from genaipocs_core.adapters.postgres import create_engine
from genaipocs_core.config import PostgresSettings, get_settings

# Nombres de Container Apps y GUID de Entra: así se pueden citar sin riesgo de inyección.
ROLE_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
GUID_PATTERN = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
DATABASE_PATTERN = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
ADMIN_DATABASE = "postgres"
PROFILE_PREFIX = ".azure-genaipocs"
MASK = "<object-id>"

type AzCli = Callable[[Sequence[str]], str]
type Profile = Literal["read", "ticketing", "triage", "cases", "specialist"]
PROFILES: tuple[Profile, ...] = get_args(Profile.__value__)
# Casos y su outbox en la misma transacción (`postgres/cases.py`), y el relay
# (`postgres/outbox.py`).
CASE_GRANTS = (
    "SELECT, INSERT ON support_cases, outbox_events",
    "UPDATE (email_id, customer_id, specialist, status, envelope, outcome, approval_id, guardrails,"
    " updated_at) ON support_cases",
    "UPDATE (available_at, attempts, published_at, last_error) ON outbox_events",
)
# Lo que hacen los repositorios de `adapters/postgres/repositories.py`. `FOR UPDATE` en `orders`
# necesita `UPDATE` en alguna columna: basta con la del estado.
TABLE_GRANTS: Mapping[Profile, tuple[str, ...]] = {
    "read": ("SELECT ON ALL TABLES IN SCHEMA public",),
    "ticketing": (
        "SELECT ON venues, events, sessions, customers, orders, refunds",
        "INSERT ON orders, refunds",
        "UPDATE (status) ON orders",
        "UPDATE (available) ON sessions",
    ),
    "triage": CASE_GRANTS,
    # Una decisión no cambia lo que se aprobó: ni la tool ni sus argumentos.
    "cases": (
        *CASE_GRANTS,
        "SELECT ON approval_requests",
        "UPDATE (status, reviewer, note, decided_at, result) ON approval_requests",
    ),
    "specialist": ("SELECT, INSERT ON approval_requests",),
}


def az(args: Sequence[str]) -> str:
    executable = shutil.which("az")
    if executable is None:
        raise RuntimeError("No encuentro la CLI de Azure (az)")
    done = subprocess.run([executable, *args], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        # Sin el stderr de az: puede llevar IDs de la suscripción o del tenant.
        raise RuntimeError(f"`az {' '.join(args[:2])}` ha fallado: revisa la sesión y los permisos")
    return done.stdout.strip()


def check_profile(environ: Mapping[str, str], cli: AzCli = az) -> None:
    """El perfil por defecto de `az` tiene sesiones de otra organización: aquí no se usa."""
    directory = environ.get("AZURE_CONFIG_DIR", "")
    if not Path(directory.replace("\\", "/")).name.startswith(PROFILE_PREFIX):
        raise RuntimeError(f"AZURE_CONFIG_DIR tiene que ser un perfil aislado ({PROFILE_PREFIX}*)")
    if cli(["account", "show", "--query", "state", "-o", "tsv"]) != "Enabled":
        raise RuntimeError("La suscripción del perfil aislado no está activa")


def identity_of(app: str, resource_group: str, cli: AzCli = az) -> str:
    """Object ID de la identidad asignada por el sistema de una Container App."""
    query = ["--query", "identity.principalId", "-o", "tsv"]
    return cli(["containerapp", "show", "-n", app, "-g", resource_group, *query])


def validate_names(role: str, resource_group: str, database: str) -> None:
    if not ROLE_PATTERN.fullmatch(role):
        raise ValueError(f"Rol no válido: {role!r} (minúsculas, cifras y guiones)")
    if not ROLE_PATTERN.fullmatch(resource_group):
        raise ValueError(f"Grupo de recursos no válido: {resource_group!r}")
    if not DATABASE_PATTERN.fullmatch(database):
        raise ValueError(f"Base de datos no válida: {database!r}")


def validate_object_id(object_id: str) -> None:
    if not GUID_PATTERN.fullmatch(object_id):
        raise ValueError("La identidad de la aplicación no tiene un object ID válido")


def principal_statement(role: str, object_id: str) -> str:
    """En la base `postgres`: crea el rol de Entra del servicio si no existe."""
    return (
        f"SELECT pgaadauth_create_principal_with_oid('{role}', '{object_id}', 'service', "
        f"false, false) WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}')"
    )


def grant_statements(role: str, database: str, profile: Profile = "read") -> list[str]:
    """En la base de la aplicación: solo lo que su perfil necesita."""
    return [
        f'GRANT CONNECT ON DATABASE "{database}" TO "{role}"',
        f'GRANT USAGE ON SCHEMA public TO "{role}"',
        *(f'GRANT {grant} TO "{role}"' for grant in TABLE_GRANTS[profile]),
    ]


async def run(
    settings: PostgresSettings, role: str, object_id: str, profile: Profile = "read"
) -> None:
    targets = [
        (
            settings.model_copy(update={"database": ADMIN_DATABASE}),
            [principal_statement(role, object_id)],
        ),
        (settings, grant_statements(role, settings.database, profile)),
    ]
    for target, statements in targets:
        engine = create_engine(target, application_name="grant-postgres-principal")
        try:
            async with engine.begin() as connection:
                for statement in statements:
                    print(f"[{target.database}] > {statement.replace(object_id, MASK)}")
                    await connection.execute(text(statement))
        finally:
            await engine.dispose()


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--app", required=True, help="Container App: nombre de su identidad y rol")
    parser.add_argument("--resource-group", required=True)
    parser.add_argument("--profile", choices=PROFILES, default="read")
    parser.add_argument("--apply", action="store_true", help="Ejecuta el SQL (sin él, dry-run).")
    args = parser.parse_args(argv)

    settings = get_settings().postgres
    try:
        # Los nombres, antes de pasarlos a `az`; el object ID, antes de ponerlo en el SQL.
        validate_names(args.app, args.resource_group, settings.database)
        check_profile(os.environ)
        object_id = identity_of(args.app, args.resource_group)
        validate_object_id(object_id)
    except (ValueError, RuntimeError) as error:
        parser.error(str(error))
    if args.apply:
        asyncio.run(run(settings, args.app, object_id, args.profile))
        print(f"Rol {args.app} con el perfil {args.profile} en {settings.database}.")
        return
    print(f"-- dry-run. En la base {ADMIN_DATABASE}:")
    print(f"{principal_statement(args.app, object_id).replace(object_id, MASK)};")
    print(f"-- En la base {settings.database}:")
    for statement in grant_statements(args.app, settings.database, args.profile):
        print(f"{statement};")


if __name__ == "__main__":
    main()
