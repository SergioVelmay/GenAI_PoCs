"""Caché del parsing gestionado (pasada 3.P2).

Document Intelligence, Bedrock Data Automation y el Layout Parser cobran por página. El ledger
evita reembeber, pero solo después de parsear: esta tabla guarda el Markdown por (parser, sha256
del fichero) para que una reentrega o una republicación del mismo PDF no se pague dos veces.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "parsed_documents",
        sa.Column("parser", sa.Text()),
        sa.Column("source_sha256", sa.String(64)),
        sa.Column("markdown", sa.Text(), nullable=False),
        sa.Column("pages", sa.Integer(), nullable=False),
        sa.Column("tables", sa.Integer(), nullable=False),
        sa.Column(
            "parsed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("parser", "source_sha256", name="pk_parsed_documents"),
    )


def downgrade() -> None:
    op.drop_table("parsed_documents")
