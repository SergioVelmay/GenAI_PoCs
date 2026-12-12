# Evals de retrieval (fase 5.2)

- Golden dataset v2: 144 preguntas ({'acl_adversarial': 14, 'cross_lingual': 19, 'factual': 78, 'filtered': 17, 'unanswerable': 16}); corpus `evals/corpus/knowledge.jsonl` (sha256 `3ac13cba8716`).
- Corpus indexado: 116 documentos / 131 chunks; embeddings `azure:text-embedding-3-small-1024`; top_k=5, candidate_k=20.
- En la nube (14 A): un embedding por consulta y el coste del servicio. Latencia desde este equipo (incluye la red y el embedding de la consulta).

## Resumen (preguntas con respuesta)

| Motor | Estrategia | Hit@1 | Hit@5 | Recall@5 | MRR | nDCG@5 | Evidencia@5 | Fugas ACL | Sin resultados (sin respuesta) | Planes fallidos | p50 ms | p95 ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| azure-pgvector:hnsw | bm25 | 0.939 | 0.983 | 0.737 | 0.954 | 0.875 | 0.983 | 0 | 10/30 | 0 | 36.0 | 60.2 |
| azure-pgvector:hnsw | vector | 1.000 | 1.000 | 0.952 | 1.000 | 0.979 | 1.000 | 0 | 2/30 | 0 | 169.6 | 210.0 |
| azure-pgvector:hnsw | hybrid | 0.991 | 1.000 | 0.838 | 0.996 | 0.937 | 1.000 | 0 | 2/30 | 0 | 176.4 | 217.1 |
| azure-pgvector:hnsw | rerank | 0.947 | 1.000 | 0.741 | 0.972 | 0.889 | 1.000 | 0 | 2/30 | 0 | 178.4 | 241.2 |
| azure-pgvector:hnsw | parent-child | 0.991 | 1.000 | 0.838 | 0.996 | 0.937 | 1.000 | 0 | 2/30 | 0 | 770.4 | 878.7 |

## Hit@5 por segmento

| Motor | Estrategia | doc_type=event_sheet (n) | doc_type=faq (n) | doc_type=policy (n) | doc_type=venue_guide (n) | language=en (n) | language=es (n) | question_type=cross_lingual (n) | question_type=factual (n) | question_type=filtered (n) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| azure-pgvector:hnsw | bm25 | 1.00 (18) | 0.95 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 0.96 (57) | 1.00 (19) | 0.97 (78) | 1.00 (17) |
| azure-pgvector:hnsw | vector | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |
| azure-pgvector:hnsw | hybrid | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |
| azure-pgvector:hnsw | rerank | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |
| azure-pgvector:hnsw | parent-child | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |

## Preguntas que ninguna estrategia acierta en el top-5 (0)

