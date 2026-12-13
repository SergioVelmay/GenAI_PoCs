# Evals de generacion (fase 5.3)

- Golden dataset v2: 144 preguntas ({'acl_adversarial': 14, 'cross_lingual': 19, 'factual': 78, 'filtered': 17, 'unanswerable': 16}); corpus sha256 `3ac13cba8716`.
- top_k=5, candidate_k=20, embeddings `hashing-1024`.
- `extractive`: la respuesta son los chunks recuperados citados (coste 0). `llm`: el modelo selecciona citas literales; el servicio rechaza citas inventadas.
- Evidencia = algun literal esperado aparece en la respuesta. Precision de citas = citas validas cuyo documento es gold (solo preguntas con respuesta).

## Resumen

| Motor | Estrategia | Modo | Evidencia | Abstencion falsa | Abstencion correcta | Validez citas | Precision citas | Citas/resp. | Rechazadas | Fugas ACL | p50 ms | p95 ms | Coste acumulado USD |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| native | hybrid | llm | 1.000 | 0.000 | 1.000 | 1.000 | 0.950 | 1.667 | 0 | 0 | 1104.4 | 2571.8 | 0.5255586 |
| llamaindex | hybrid | llm | 1.000 | 0.000 | 1.000 | 1.000 | 1.000 | 1.583 | 0 | 0 | 987.0 | 1651.6 | 1.0021658 |

## Abstencion / evidencia por tipo de pregunta

| Motor | Estrategia | acl_adversarial (n) | cross_lingual (n) | factual (n) | filtered (n) | unanswerable (n) |
|---|---|---:|---:|---:|---:|---:|
| native | hybrid | 1.00 / 0.00 (4) | 0.00 / 1.00 (4) | 0.00 / 1.00 (4) | 0.00 / 1.00 (4) | 1.00 / 0.00 (4) |
| llamaindex | hybrid | 1.00 / 0.00 (4) | 0.00 / 1.00 (4) | 0.00 / 1.00 (4) | 0.00 / 1.00 (4) | 1.00 / 0.00 (4) |

## Jueces LLM

| Motor | Estrategia | Juez | Muestras | Errores juez | faithfulness | answer_relevancy | context_precision | context_recall |
|---|---|---|---:|---:|---:|---:|---:|---:|
| native | hybrid | ragas | 12 | 0 | 1.000 | 0.515 | 0.781 | 1.000 |
| llamaindex | hybrid | ragas | 12 | 0 | 1.000 | 0.511 | 0.792 | 1.000 |

Llamadas y coste por modelo (acumulado):

- native / hybrid: `gpt-5.6-luna-2026-07-09` 5 llamadas / 0.0007794 USD, `gpt-5.6-sol-2026-07-09` 116 llamadas / 0.4972244 USD, `gpt-5.6-terra-2026-07-09` 15 llamadas / 0.0275548 USD
- llamaindex / hybrid: `gpt-5.6-luna-2026-07-09` 9 llamadas / 0.0014360 USD, `gpt-5.6-sol-2026-07-09` 232 llamadas / 0.9417350 USD, `gpt-5.6-terra-2026-07-09` 31 llamadas / 0.0589948 USD
