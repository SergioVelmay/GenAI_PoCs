"""Caché del parsing gestionado en PostgreSQL (pasada 3.P2): tabla `parsed_documents`."""

from __future__ import annotations

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from genaipocs_core.adapters.postgres.tables import ParsedDocumentRow
from genaipocs_core.ports import ParsedDocument


class PostgresParseCache:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def get(self, parser: str, source_sha256: str) -> ParsedDocument | None:
        async with self._session_factory() as session:
            row = await session.get(ParsedDocumentRow, (parser, source_sha256))
        if row is None:
            return None
        return ParsedDocument(row.markdown, row.parser, pages=row.pages, tables=row.tables)

    async def put(self, source_sha256: str, parsed: ParsedDocument) -> None:
        # Dos workers pueden parsear el mismo fichero a la vez: gana el primero y el resultado
        # es el mismo (mismo fichero, mismo parser).
        stmt = (
            insert(ParsedDocumentRow)
            .values(
                parser=parsed.parser,
                source_sha256=source_sha256,
                markdown=parsed.markdown,
                pages=parsed.pages,
                tables=parsed.tables,
            )
            .on_conflict_do_nothing(
                index_elements=[ParsedDocumentRow.parser, ParsedDocumentRow.source_sha256]
            )
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(stmt)
