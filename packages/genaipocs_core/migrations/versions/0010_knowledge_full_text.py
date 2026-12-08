"""Búsqueda de texto completo en `knowledge_chunks` (pasada 4.P1).

El carril B sobre PostgreSQL (Aurora, Flexible Server, AlloyDB) busca en la propia base de datos:
léxico con `tsvector` + GIN, vector con el índice ANN y la fusión RRF en una sola consulta. La
columna es generada (la escribe PostgreSQL, no la ingesta) y usa el diccionario del idioma del
chunk (`spanish`, `english` o `simple`), con el título delante como en los embeddings.

`ADD COLUMN ... STORED` reescribe la tabla: con miles de chunks son segundos; con millones,
habría que hacerlo en una ventana o con una columna normal rellenada por lotes.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-07
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Misma expresión que `KnowledgeChunkRow.search_vector` (tables.py): `to_tsvector(regconfig,
# text)` es IMMUTABLE, condición para una columna generada.
SEARCH_VECTOR = (
    "to_tsvector("
    "CASE attributes->>'language' "
    "WHEN 'es' THEN 'spanish'::regconfig "
    "WHEN 'en' THEN 'english'::regconfig "
    "ELSE 'simple'::regconfig END, "
    "coalesce(attributes->>'title', '') || ' ' || text)"
)


def upgrade() -> None:
    op.execute(
        "ALTER TABLE knowledge_chunks "
        f"ADD COLUMN search_vector tsvector GENERATED ALWAYS AS ({SEARCH_VECTOR}) STORED"
    )
    op.create_index(
        "ix_knowledge_chunks_search_vector",
        "knowledge_chunks",
        ["search_vector"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_knowledge_chunks_search_vector", table_name="knowledge_chunks")
    op.drop_column("knowledge_chunks", "search_vector")
