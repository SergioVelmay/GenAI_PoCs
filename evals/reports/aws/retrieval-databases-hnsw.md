# Evals de retrieval (fase 5.2)

- Golden dataset v2: 144 preguntas ({'acl_adversarial': 14, 'cross_lingual': 19, 'factual': 78, 'filtered': 17, 'unanswerable': 16}); corpus `evals/corpus/knowledge.jsonl` (sha256 `3ac13cba8716`).
- Corpus indexado: 116 documentos / 131 chunks; embeddings `bedrock:titan-embed-text-v2-1024`; top_k=5, candidate_k=20.
- En la nube (14 A): un embedding por consulta y el coste del servicio. Latencia desde este equipo (incluye la red y el embedding de la consulta).

## Resumen (preguntas con respuesta)

| Motor | Estrategia | Hit@1 | Hit@5 | Recall@5 | MRR | nDCG@5 | Evidencia@5 | Fugas ACL | Sin resultados (sin respuesta) | Planes fallidos | p50 ms | p95 ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| aws-pgvector:hnsw | bm25 | 0.939 | 0.983 | 0.737 | 0.954 | 0.875 | 0.983 | 0 | 10/30 | 0 | 657.6 | 1029.1 |
| aws-pgvector:hnsw | vector | 0.991 | 1.000 | 0.991 | 0.996 | 0.980 | 1.000 | 0 | 2/30 | 0 | 1913.2 | 2337.2 |
| aws-pgvector:hnsw | hybrid | 0.974 | 1.000 | 0.868 | 0.985 | 0.941 | 1.000 | 0 | 2/30 | 0 | 1935.0 | 2364.6 |
| aws-pgvector:hnsw | rerank | 0.921 | 1.000 | 0.741 | 0.956 | 0.878 | 1.000 | 0 | 2/30 | 0 | 1954.2 | 3647.0 |

## Hit@5 por segmento

| Motor | Estrategia | doc_type=event_sheet (n) | doc_type=faq (n) | doc_type=policy (n) | doc_type=venue_guide (n) | language=en (n) | language=es (n) | question_type=cross_lingual (n) | question_type=factual (n) | question_type=filtered (n) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| aws-pgvector:hnsw | bm25 | 1.00 (18) | 0.95 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 0.96 (57) | 1.00 (19) | 0.97 (78) | 1.00 (17) |
| aws-pgvector:hnsw | vector | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |
| aws-pgvector:hnsw | hybrid | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |
| aws-pgvector:hnsw | rerank | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |

## Preguntas que ninguna estrategia acierta en el top-5 (0)

