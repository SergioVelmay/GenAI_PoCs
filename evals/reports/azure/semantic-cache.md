# Caché semántica: calibración del umbral

Embeddings: `azure` · dataset `semantic-cache-v1.jsonl` (36 casos).

**Umbral recomendado (con guarda de facetas): 0.75** → 17/17 paráfrasis reutilizadas (100%), 0 falsos aciertos.
Sin guarda, para no servir respuestas equivocadas hay que subir el umbral a 0.99, y entonces se reutilizan 0/17 (0%).

| Umbral | Guarda | Paráfrasis reutilizadas | Falsos aciertos | Límite conocido | Personales guardadas |
|---:|:---:|---:|---:|---:|---:|
| 0.5 | sí | 17/17 (100%) | 0 | 1 | 0 |
| 0.55 | sí | 17/17 (100%) | 0 | 1 | 0 |
| 0.6 | sí | 17/17 (100%) | 0 | 1 | 0 |
| 0.65 | sí | 17/17 (100%) | 0 | 1 | 0 |
| 0.7 | sí | 17/17 (100%) | 0 | 1 | 0 |
| 0.75 | sí | 17/17 (100%) | 0 | 1 | 0 |
| 0.8 | sí | 15/17 (88%) | 0 | 1 | 0 |
| 0.85 | sí | 14/17 (82%) | 0 | 1 | 0 |
| 0.9 | sí | 9/17 (53%) | 0 | 1 | 0 |
| 0.95 | sí | 4/17 (24%) | 0 | 0 | 0 |
| 0.99 | sí | 0/17 (0%) | 0 | 0 | 0 |
| 0.5 | no | 17/17 (100%) | 12 | 1 | 0 |
| 0.55 | no | 17/17 (100%) | 12 | 1 | 0 |
| 0.6 | no | 17/17 (100%) | 11 | 1 | 0 |
| 0.65 | no | 17/17 (100%) | 10 | 1 | 0 |
| 0.7 | no | 17/17 (100%) | 6 | 1 | 0 |
| 0.75 | no | 17/17 (100%) | 4 | 1 | 0 |
| 0.8 | no | 15/17 (88%) | 4 | 1 | 0 |
| 0.85 | no | 14/17 (82%) | 4 | 1 | 0 |
| 0.9 | no | 9/17 (53%) | 3 | 1 | 0 |
| 0.95 | no | 4/17 (24%) | 1 | 0 | 0 |
| 0.99 | no | 0/17 (0%) | 0 | 0 | 0 |

## Casos en el umbral recomendado

| Caso | Tipo | Similitud | ¿Debe acertar? | Decisión |
|---|---|---:|:---:|---|
| para-doors-es | paraphrase | 0.947 | sí | hit |
| para-print-es | paraphrase | 0.774 | sí | hit |
| para-app-es | paraphrase | 0.877 | sí | hit |
| para-refund-candlelit-es | paraphrase | 0.832 | sí | hit |
| para-age-nightlife-es | paraphrase | 0.958 | sí | hit |
| para-date-theatre-es | paraphrase | 0.954 | sí | hit |
| para-doors-en | paraphrase | 0.940 | sí | hit |
| para-print-en | paraphrase | 0.881 | sí | hit |
| para-refund-food-en | paraphrase | 0.867 | sí | hit |
| para-support-hours-es | paraphrase | 0.939 | sí | hit |
| para-cancelled-es | paraphrase | 0.899 | sí | hit |
| para-kids-exhibition-es | paraphrase | 0.930 | sí | hit |
| para-refund-theatre-en | paraphrase | 0.852 | sí | hit |
| para-venue-access-es | paraphrase | 0.954 | sí | hit |
| para-age-nightlife-en | paraphrase | 0.972 | sí | hit |
| para-refund-tours-es | paraphrase | 0.778 | sí | hit |
| para-city-alias-es | paraphrase | 0.942 | sí | hit |
| trap-city-es | trap | 0.623 | no | below_threshold |
| trap-city-en | trap | 0.748 | no | below_threshold |
| trap-city-alias-es | trap | 0.592 | no | below_threshold |
| trap-city-missing-es | trap | 0.850 | no | facet_mismatch |
| trap-category-es | trap | 0.735 | no | below_threshold |
| trap-category-en | trap | 0.686 | no | below_threshold |
| trap-operation-es | trap | 0.653 | no | below_threshold |
| trap-operation-en | trap | 0.690 | no | below_threshold |
| trap-operation-transfer-es | trap | 0.675 | no | below_threshold |
| trap-number-tickets-es | trap | 0.912 | no | facet_mismatch |
| trap-number-minutes-es | trap | 0.943 | no | facet_mismatch |
| trap-event-id | trap | 0.984 | no | facet_mismatch |
| trap-language | trap | 0.546 | no | miss |
| trap-acl | trap | 1.000 | no | miss |
| personal-order-identical | personal | 1.000 | no | personal |
| personal-order-en | personal | 0.980 | no | personal |
| personal-email | personal | 0.865 | no | personal |
| personal-refund-status | personal | 0.944 | no | personal |
| gap-negation | trap | 0.931 | no | falso acierto (límite conocido) |

Coste de embeddings: ~0.000012 €.
