# Evals de retrieval (fase 5.2)

- Golden dataset v2: 144 preguntas ({'acl_adversarial': 14, 'cross_lingual': 19, 'factual': 78, 'filtered': 17, 'unanswerable': 16}); corpus `evals/corpus/knowledge.jsonl` (sha256 `3ac13cba8716`).
- Corpus indexado: 116 documentos / 131 chunks; embeddings `azure:text-embedding-3-small-1024`; top_k=5, candidate_k=20.
- Coste: 0 (todo local). Latencia medida en este equipo, solo orientativa.
- Limitacion: con embeddings `hashing` las cifras de `vector` validan el arnes, no la calidad semantica; BM25 si es una baseline legitima.

## Resumen (preguntas con respuesta)

| Motor | Estrategia | Hit@1 | Hit@5 | Recall@5 | MRR | nDCG@5 | Evidencia@5 | Fugas ACL | Sin resultados (sin respuesta) | Planes fallidos | p50 ms | p95 ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| azure | bm25 | 0.983 | 1.000 | 0.746 | 0.990 | 0.904 | 1.000 | 0 | 3/30 | 0 | 38.4 | 65.2 |
| azure | vector | 1.000 | 1.000 | 0.952 | 1.000 | 0.979 | 1.000 | 0 | 2/30 | 0 | 189.7 | 264.9 |
| azure | hybrid | 1.000 | 1.000 | 0.794 | 1.000 | 0.923 | 1.000 | 0 | 2/30 | 0 | 191.0 | 255.5 |
| azure | rewrite | 0.956 | 1.000 | 0.763 | 0.974 | 0.894 | 1.000 | 0 | 4/30 | 2 | 1199.7 | 1732.5 |
| azure | hyde | 1.000 | 1.000 | 0.939 | 1.000 | 0.966 | 1.000 | 0 | 4/30 | 2 | 1706.7 | 2431.3 |
| azure | subquestions | 0.947 | 0.991 | 0.781 | 0.968 | 0.899 | 0.991 | 0 | 4/30 | 2 | 1604.9 | 2541.9 |
| azure | router | 0.956 | 0.956 | 0.794 | 0.956 | 0.892 | 0.956 | 0 | 4/30 | 2 | 1915.0 | 2556.0 |
| azure | auto | 0.772 | 0.772 | 0.711 | 0.772 | 0.743 | 0.772 | 0 | 4/30 | 2 | 1481.8 | 2423.6 |

## Hit@5 por segmento

| Motor | Estrategia | doc_type=event_sheet (n) | doc_type=faq (n) | doc_type=policy (n) | doc_type=venue_guide (n) | language=en (n) | language=es (n) | question_type=cross_lingual (n) | question_type=factual (n) | question_type=filtered (n) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| azure | bm25 | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |
| azure | vector | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |
| azure | hybrid | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |
| azure | rewrite | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |
| azure | hyde | 1.00 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 1.00 (57) | 1.00 (19) | 1.00 (78) | 1.00 (17) |
| azure | subquestions | 0.94 (18) | 1.00 (40) | 1.00 (36) | 1.00 (20) | 1.00 (57) | 0.98 (57) | 0.95 (19) | 1.00 (78) | 1.00 (17) |
| azure | router | 1.00 (18) | 0.88 (40) | 1.00 (36) | 1.00 (20) | 0.98 (57) | 0.93 (57) | 1.00 (19) | 0.94 (78) | 1.00 (17) |
| azure | auto | 0.11 (18) | 0.75 (40) | 1.00 (36) | 1.00 (20) | 0.77 (57) | 0.77 (57) | 0.58 (19) | 0.77 (78) | 1.00 (17) |

## Preguntas que ninguna estrategia acierta en el top-5 (0)

