# Idioma del cliente en `search_knowledge`: filtro frente a preferencia

Embeddings `bedrock`, preguntas en español del golden, Hit@3.

| Motor | Búsqueda | Preguntas | Con filtro | Con preferencia |
|---|---|---|---|---|
| native | vector | solo en inglés | 0/19 | 19/19 ✅ |
| native | vector | políticas y FAQ | 30/30 | 30/30 = |
| native | vector | políticas y FAQ con filtros | 6/8 | 7/8 ✅ |
| native | bm25 | solo en inglés | 0/19 | 9/19 ✅ |
| native | bm25 | políticas y FAQ | 30/30 | 30/30 = |
| native | bm25 | políticas y FAQ con filtros | 7/8 | 7/8 = |
| native | hybrid | solo en inglés | 0/19 | 17/19 ✅ |
| native | hybrid | políticas y FAQ | 30/30 | 30/30 = |
| native | hybrid | políticas y FAQ con filtros | 7/8 | 7/8 = |

Coste estimado de los embeddings: 0,000877 €.
