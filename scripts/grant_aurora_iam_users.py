"""Usuarios de Aurora con IAM y mínimo privilegio, uno por servicio de ECS (fase 13.7).

Terraform no ejecuta SQL: este script va después del `apply` y de las migraciones. Crea cada rol con
`rds_iam` (entra con un token de 15 minutos de su rol de tarea, sin contraseña) y solo los permisos
que usan sus consultas. El equivalente en Azure es `grant_postgres_principal.py` (14 B.8).

Uso (`POSTGRES__*` del administrador: en Aurora exprés, `postgres` con POSTGRES__AUTH=aws):
    uv run python scripts/grant_aurora_iam_users.py            # imprime el SQL
    uv run python scripts/grant_aurora_iam_users.py --apply

Idempotente: no recrea un rol que existe y los GRANT se repiten sin efecto.
"""

from __future__ import annotations

import argparse
import asyncio
import re
from collections.abc import Mapping, Sequence

from sqlalchemy import text

from genaipocs_core.adapters.postgres import create_engine
from genaipocs_core.config import PostgresSettings, get_settings

NAME_PATTERN = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
# Lo que hace `adapters/postgres/approvals.py`: los especialistas piden la aprobación y leen su
# estado. No leen clientes ni pedidos en la base: eso va por ticketing_api.
_APPROVALS = ("SELECT, INSERT, UPDATE ON approval_requests",)
# Las claves son los nombres de `postgres_users` en `services_agents.tf`.
USER_GRANTS: Mapping[str, tuple[str, ...]] = {
    "ticketing_api": (
        "SELECT ON venues, events, sessions, customers, orders, refunds",
        "INSERT ON orders, refunds",
        # `FOR UPDATE` en `orders` necesita UPDATE en alguna columna: basta con la del estado.
        "UPDATE (status) ON orders",
        "UPDATE (available) ON sessions",
    ),
    "agent_refunds": _APPROVALS,
    "agent_creative": _APPROVALS,
    "agent_knowledge": _APPROVALS,
}


def statements(user: str, database: str) -> list[str]:
    for name in (user, database):
        if not NAME_PATTERN.fullmatch(name):
            raise ValueError(f"Nombre no válido: {name!r} (minúsculas, cifras y guion bajo)")
    create = (
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{user}') "
        f"THEN CREATE ROLE {user} LOGIN; END IF; END $$"
    )
    return [
        create,
        f"GRANT rds_iam TO {user}",
        f"GRANT CONNECT ON DATABASE {database} TO {user}",
        f"GRANT USAGE ON SCHEMA public TO {user}",
        *(f"GRANT {grant} TO {user}" for grant in USER_GRANTS[user]),
    ]


async def apply(settings: PostgresSettings, sql: Sequence[str]) -> None:
    engine = create_engine(settings, application_name="grant-aurora-iam-users")
    try:
        async with engine.begin() as connection:
            for statement in sql:
                await connection.execute(text(statement))
    finally:
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Usuarios de Aurora con IAM, uno por servicio")
    parser.add_argument("--apply", action="store_true", help="Ejecuta el SQL (sin él, dry-run).")
    args = parser.parse_args(argv)

    settings = get_settings().postgres
    sql = [line for user in USER_GRANTS for line in statements(user, settings.database)]
    for statement in sql:
        print(f"> {statement}")
    if not args.apply:
        print("Dry-run: nada ejecutado. Con --apply se ejecuta.")
        return
    asyncio.run(apply(settings, sql))
    print(f"{len(USER_GRANTS)} usuarios al día en {settings.database}.")


if __name__ == "__main__":
    main()
