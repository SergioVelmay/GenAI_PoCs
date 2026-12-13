# Evals de generacion (fase 5.3)

- Golden dataset v2: 144 preguntas ({'acl_adversarial': 14, 'cross_lingual': 19, 'factual': 78, 'filtered': 17, 'unanswerable': 16}); corpus sha256 `3ac13cba8716`.
- top_k=5, candidate_k=20, embeddings `hashing-1024`.
- `extractive`: la respuesta son los chunks recuperados citados (coste 0). `llm`: el modelo selecciona citas literales; el servicio rechaza citas inventadas.
- Evidencia = algun literal esperado aparece en la respuesta. Precision de citas = citas validas cuyo documento es gold (solo preguntas con respuesta).

## Resumen

| Motor | Estrategia | Modo | Evidencia | Abstencion falsa | Abstencion correcta | Validez citas | Precision citas | Citas/resp. | Rechazadas | Fugas ACL | p50 ms | p95 ms | Coste acumulado USD |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| native | hybrid | llm | 1.000 | 0.000 | 1.000 | 1.000 | 0.947 | 1.583 | 0 | 0 | 959.9 | 2571.5 | 0.1206508 |
| llamaindex | hybrid | llm | 1.000 | 0.000 | 1.000 | 1.000 | 1.000 | 1.583 | 0 | 0 | 1086.1 | 1626.0 | 0.2352930 |

## Abstencion / evidencia por tipo de pregunta

| Motor | Estrategia | acl_adversarial (n) | cross_lingual (n) | factual (n) | filtered (n) | unanswerable (n) |
|---|---|---:|---:|---:|---:|---:|
| native | hybrid | 1.00 / 0.00 (4) | 0.00 / 1.00 (4) | 0.00 / 1.00 (4) | 0.00 / 1.00 (4) | 1.00 / 0.00 (4) |
| llamaindex | hybrid | 1.00 / 0.00 (4) | 0.00 / 1.00 (4) | 0.00 / 1.00 (4) | 0.00 / 1.00 (4) | 1.00 / 0.00 (4) |

## Jueces LLM

| Motor | Estrategia | Juez | Muestras | Errores juez | faithfulness | answer_relevancy | context_precision | context_recall |
|---|---|---|---:|---:|---:|---:|---:|---:|
| native | hybrid | native | 12 | 0 | 1.000 | 1.000 | 0.781 | 1.000 |
| llamaindex | hybrid | native | 12 | 0 | 1.000 | 1.000 | 0.792 | 1.000 |

Llamadas y coste por modelo (acumulado):

- native / hybrid: `gpt-5.6-luna-2026-07-09` 5 llamadas / 0.0007398 USD, `gpt-5.6-sol-2026-07-09` 12 llamadas / 0.087586 USD, `gpt-5.6-terra-2026-07-09` 15 llamadas / 0.032325 USD
- llamaindex / hybrid: `gpt-5.6-luna-2026-07-09` 9 llamadas / 0.0013964 USD, `gpt-5.6-sol-2026-07-09` 24 llamadas / 0.1701316 USD, `gpt-5.6-terra-2026-07-09` 31 llamadas / 0.063765 USD
