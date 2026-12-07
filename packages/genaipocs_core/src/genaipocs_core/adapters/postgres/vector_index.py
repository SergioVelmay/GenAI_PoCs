"""Índice ANN de `knowledge_chunks` en cada PostgreSQL gestionado (pasada 4.P2).

La consulta no cambia (`ORDER BY embedding <=> :embedding`); cambian el índice y sus parámetros
de sesión:

- **HNSW** (pgvector: Docker, Aurora, Cloud SQL): build con `m` y `ef_construction`; búsqueda
  con `hnsw.ef_search` y `hnsw.iterative_scan`.
- **DiskANN** (Flexible Server, `pg_diskann`): build con `max_neighbors` y `l_value_ib`; búsqueda
  con `diskann.l_value_is` y `diskann.iterative_search`.
- **ScaNN** (AlloyDB, `alloydb_scann`): build con `num_leaves` y `quantizer`; búsqueda con
  `scann.num_leaves_to_search` (por defecto, el 1 % de las hojas).

Con filtros, HNSW y DiskANN siguen buscando por lotes (`relaxed_order`) hasta llenar el `LIMIT`;
por eso `PgRetrieval` reordena fuera del CTE. ScaNN filtra *inline* cuando el planificador lo
decide; con pocos resultados se comprueba en la nube (pendientes).

La migración 0003 crea el HNSW. En la nube, `scripts/provision_vector_index.py` crea el índice
elegido **antes** de borrar los otros (nunca hay una ventana sin índice); a partir de ahí el
índice vectorial no lo gestiona Alembic.
"""

from __future__ import annotations

import math
from typing import Literal

type VectorIndex = Literal["hnsw", "diskann", "scann"]

TABLE = "knowledge_chunks"
INDEX_NAMES: dict[VectorIndex, str] = {
    "hnsw": "ix_knowledge_chunks_embedding_hnsw",
    "diskann": "ix_knowledge_chunks_embedding_diskann",
    "scann": "ix_knowledge_chunks_embedding_scann",
}
EXTENSIONS: dict[VectorIndex, str] = {
    "hnsw": "vector",
    "diskann": "pg_diskann",
    "scann": "alloydb_scann",
}
# Valores recomendados por cada proveedor para menos de 1 M de filas.
HNSW_EF_SEARCH = 40
DISKANN_L_VALUE_IS = 100


def session_settings(index: VectorIndex, top_k: int) -> dict[str, str]:
    """Parámetros `SET LOCAL` de la búsqueda; la lista de candidatos nunca menor que `top_k`."""
    match index:
        case "hnsw":
            return {
                "hnsw.iterative_scan": "relaxed_order",
                "hnsw.ef_search": str(max(HNSW_EF_SEARCH, top_k)),
            }
        case "diskann":
            return {
                "diskann.iterative_search": "relaxed_order",
                "diskann.l_value_is": str(max(DISKANN_L_VALUE_IS, top_k)),
            }
        case "scann":
            return {}


def scann_num_leaves(rows: int) -> int:
    """Raíz cuadrada de las filas (árbol de dos niveles, < 10 M filas). ScaNN no se construye si
    hay menos filas que hojas."""
    return max(1, round(math.sqrt(rows)))


def index_statements(index: VectorIndex, *, rows: int) -> list[str]:
    """DDL idempotente: extensión, índice nuevo, borrado de los otros y estadísticas.

    `CONCURRENTLY` no bloquea las escrituras de la ingesta (exige *autocommit*). ScaNN no lo
    documenta: su `CREATE INDEX` bloquea las escrituras mientras se construye.
    """
    name = INDEX_NAMES[index]
    statements = [f"CREATE EXTENSION IF NOT EXISTS {EXTENSIONS[index]} CASCADE"]
    match index:
        case "hnsw":
            statements.append(
                f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON {TABLE}"
                " USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
            )
        case "diskann":
            statements.append(
                f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON {TABLE}"
                " USING diskann (embedding vector_cosine_ops)"
                " WITH (max_neighbors = 32, l_value_ib = 100)"
            )
        case "scann":
            if rows < 1:
                raise ValueError("ScaNN no se construye sobre una tabla vacía: indexa antes")
            # MANUAL: AUTO exige 10 000 filas o la creación diferida (preview).
            statements.append(
                f"CREATE INDEX IF NOT EXISTS {name} ON {TABLE}"
                " USING scann (embedding cosine)"
                f" WITH (mode = 'MANUAL', num_leaves = {scann_num_leaves(rows)},"
                " quantizer = 'SQ8')"
            )
    statements += [
        f"DROP INDEX CONCURRENTLY IF EXISTS {other}"
        for kind, other in INDEX_NAMES.items()
        if kind != index
    ]
    statements.append(f"ANALYZE {TABLE}")
    return statements
