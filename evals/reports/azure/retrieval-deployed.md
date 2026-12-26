# Evals de retrieval (fase 5.2)

- Golden dataset v2: 144 preguntas ({'acl_adversarial': 14, 'cross_lingual': 19, 'factual': 78, 'filtered': 17, 'unanswerable': 16}); corpus `evals/corpus/knowledge.jsonl` (sha256 `3ac13cba8716`).
- Corpus indexado: 116 documentos / 131 chunks; embeddings `azure:text-embedding-3-small-1024`; top_k=5, candidate_k=20.
- En la nube (14 A): un embedding por consulta y el coste del servicio. Latencia desde este equipo (incluye la red y el embedding de la consulta).

## Resumen (preguntas con respuesta)

| Motor | Estrategia | Hit@1 | Hit@5 | Recall@5 | MRR | nDCG@5 | Evidencia@5 | Fugas ACL | Sin resultados (sin respuesta) | Planes fallidos | p50 ms | p95 ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| azure-cosmos (cosmos:azure:account) | bm25 | 0.789 | 0.974 | 0.746 | 0.859 | 0.819 | 0.983 | 0 | 5/30 | 0 | 588.4 | 880.2 |
| azure-cosmos (cosmos:azure:account) | vector | 1.000 | 1.000 | 0.952 | 1.000 | 0.979 | 1.000 | 0 | 2/30 | 0 | 228.1 | 295.3 |
| azure-cosmos (cosmos:azure:account) | hybrid | 1.000 | 1.000 | 0.855 | 1.000 | 0.942 | 1.000 | 0 | 2/30 | 0 | 516.7 | 631.4 |
| azure-pgvector (pgvector:azure:diskann) | bm25 | 0.939 | 0.983 | 0.737 | 0.954 | 0.875 | 0.983 | 0 | 10/30 | 0 | 478.8 | 716.7 |
| azure-pgvector (pgvector:azure:diskann) | vector | 1.000 | 1.000 | 0.952 | 1.000 | 0.979 | 1.000 | 0 | 2/30 | 0 | 673.0 | 760.1 |
| azure-pgvector (pgvector:azure:diskann) | hybrid | 0.991 | 1.000 | 0.838 | 0.996 | 0.937 | 1.000 | 0 | 2/30 | 0 | 705.1 | 807.4 |
| azure-search (azure_search:azure) | bm25 | 0.983 | 1.000 | 0.746 | 0.990 | 0.904 | 1.000 | 0 | 3/30 | 0 | 198.4 | 307.3 |
| azure-search (azure_search:azure) | vector | 1.000 | 1.000 | 0.952 | 1.000 | 0.979 | 1.000 | 0 | 2/30 | 0 | 280.6 | 386.2 |
| azure-search (azure_search:azure) | hybrid | 1.000 | 1.000 | 0.794 | 1.000 | 0.924 | 1.000 | 0 | 2/30 | 0 | 286.2 | 353.9 |

## Hit@5 por segmento

| Motor | Estrategia | doc_type=event_sheet (n) | doc_type=faq (n) | doc_type=policy (n) | doc_type=venue_guide (n) | language=en (n) | language=es (n) | question_type=cross_lingual (n) | question_type=factual (n) | question_type=filtered (n) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| azure-cosmos (cosmos:azure:account) | bm25 | 1.00 (18) | 1.00 (40) | 0.92 (36) | 1.00 (20) | 1.00 (57) | 0.95 (57) | 1.00 (19) | 0.96 (78) | 1.00 (17) |
| azure-cosmos (cosmos:azure:account) | vector | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |
| azure-cosmos (cosmos:azure:account) | hybrid | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |
| azure-pgvector (pgvector:azure:diskann) | bm25 | 1.00 (18) | 0.95 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 0.96 (57) | 1.00 (19) | 0.97 (78) | 1.00 (17) |
| azure-pgvector (pgvector:azure:diskann) | vector | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |
| azure-pgvector (pgvector:azure:diskann) | hybrid | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |
| azure-search (azure_search:azure) | bm25 | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |
| azure-search (azure_search:azure) | vector | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |
| azure-search (azure_search:azure) | hybrid | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |

## Preguntas que ninguna estrategia acierta en el top-5 (0)

## Servicios desplegados (medido el 2026-12-26, golden v2)

| Etiqueta | Backend | Autenticación |
|---|---|---|
| azure-cosmos | `cosmos:azure:account` | sin token |
| azure-pgvector | `pgvector:azure:diskann` | sin token |
| azure-search | `azure_search:azure` | sin token |
