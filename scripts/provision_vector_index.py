"""Índice ANN de `knowledge_chunks` en cada PostgreSQL gestionado (pasada 4.P2).

HNSW en pgvector (Docker, Aurora), DiskANN en Azure Flexible Server (`pg_diskann`) y ScaNN en
AlloyDB (`alloydb_scann`). Crea el índice elegido **antes** de borrar los otros y es idempotente.
La extensión tiene que estar permitida en el servidor (Flexible Server: `azure.extensions`, lo
pone Terraform en la 4.P3).

Uso:
    uv run python scripts/provision_vector_index.py --index diskann            # dry-run: el SQL
    uv run python scripts/provision_vector_index.py --index scann --rows 131   # dry-run de ScaNN
    uv run python scripts/provision_vector_index.py --index diskann --apply    # lo ejecuta

Con `--apply` conecta con `POSTGRES__*` (también sin contraseña: `POSTGRES__AUTH`) y, en ScaNN,
cuenta las filas para elegir `num_leaves`. Después, `POSTGRES__VECTOR_INDEX` igual al índice.
"""

from __future__ import annotations

import argparse
import asyncio
from typing import cast

from sqlalchemy import text

from genaipocs_core.adapters.postgres import create_engine
from genaipocs_core.adapters.postgres.vector_index import (
    INDEX_NAMES,
    TABLE,
    VectorIndex,
    index_statements,
)
from genaipocs_core.config import PostgresSettings, get_settings


async def apply(settings: PostgresSettings, index: VectorIndex) -> None:
    engine = create_engine(
        settings, application_name="provision-vector-index", statement_timeout_ms=0
    )
    try:
        # CONCURRENTLY no admite transacciones: cada sentencia, en autocommit.
        async with engine.connect() as connection:
            connection = await connection.execution_options(isolation_level="AUTOCOMMIT")
            rows = int(await connection.scalar(text(f"SELECT count(*) FROM {TABLE}")) or 0)
            for statement in index_statements(index, rows=rows):
                print(f"> {statement}")
                await connection.execute(text(statement))
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--index", choices=list(INDEX_NAMES), default=None)
    parser.add_argument("--rows", type=int, default=10_000, help="Filas estimadas (dry-run).")
    parser.add_argument("--apply", action="store_true", help="Ejecuta el DDL (sin él, dry-run).")
    args = parser.parse_args()

    settings = get_settings().postgres
    index = cast(VectorIndex, args.index or settings.vector_index)
    if args.apply:
        asyncio.run(apply(settings, index))
        print(f"Índice {INDEX_NAMES[index]} listo. POSTGRES__VECTOR_INDEX={index}")
        return
    print(f"-- dry-run ({index}, {args.rows} filas estimadas). Con --apply se ejecuta.")
    for statement in index_statements(index, rows=args.rows):
        print(f"{statement};")


if __name__ == "__main__":
    main()
