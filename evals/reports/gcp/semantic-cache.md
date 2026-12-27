# Caché semántica: calibración del umbral

Embeddings: `gcp` · dataset `semantic-cache-v1.jsonl` (36 casos).

**Umbral recomendado (con guarda de facetas): 0.9** → 17/17 paráfrasis reutilizadas (100%), 0 falsos aciertos.
Sin guarda, para no servir respuestas equivocadas hay que subir el umbral a 0.99, y entonces se reutilizan 1/17 (6%).

| Umbral | Guarda | Paráfrasis reutilizadas | Falsos aciertos | Límite conocido | Personales guardadas |
|---:|:---:|---:|---:|---:|---:|
| 0.5 | sí | 17/17 (100%) | 0 | 1 | 0 |
| 0.55 | sí | 17/17 (100%) | 0 | 1 | 0 |
| 0.6 | sí | 17/17 (100%) | 0 | 1 | 0 |
| 0.65 | sí | 17/17 (100%) | 0 | 1 | 0 |
| 0.7 | sí | 17/17 (100%) | 0 | 1 | 0 |
| 0.75 | sí | 17/17 (100%) | 0 | 1 | 0 |
| 0.8 | sí | 17/17 (100%) | 0 | 1 | 0 |
| 0.85 | sí | 17/17 (100%) | 0 | 1 | 0 |
| 0.9 | sí | 17/17 (100%) | 0 | 1 | 0 |
| 0.95 | sí | 11/17 (65%) | 0 | 1 | 0 |
| 0.99 | sí | 1/17 (6%) | 0 | 0 | 0 |
| 0.5 | no | 17/17 (100%) | 12 | 1 | 0 |
| 0.55 | no | 17/17 (100%) | 12 | 1 | 0 |
| 0.6 | no | 17/17 (100%) | 12 | 1 | 0 |
| 0.65 | no | 17/17 (100%) | 12 | 1 | 0 |
| 0.7 | no | 17/17 (100%) | 12 | 1 | 0 |
| 0.75 | no | 17/17 (100%) | 11 | 1 | 0 |
| 0.8 | no | 17/17 (100%) | 9 | 1 | 0 |
| 0.85 | no | 17/17 (100%) | 4 | 1 | 0 |
| 0.9 | no | 17/17 (100%) | 2 | 1 | 0 |
| 0.95 | no | 11/17 (65%) | 1 | 1 | 0 |
| 0.99 | no | 1/17 (6%) | 0 | 0 | 0 |

## Casos en el umbral recomendado

| Caso | Tipo | Similitud | ¿Debe acertar? | Decisión |
|---|---|---:|:---:|---|
| para-doors-es | paraphrase | 0.970 | sí | hit |
| para-print-es | paraphrase | 0.939 | sí | hit |
| para-app-es | paraphrase | 0.969 | sí | hit |
| para-refund-candlelit-es | paraphrase | 0.901 | sí | hit |
| para-age-nightlife-es | paraphrase | 0.989 | sí | hit |
| para-date-theatre-es | paraphrase | 0.988 | sí | hit |
| para-doors-en | paraphrase | 0.967 | sí | hit |
| para-print-en | paraphrase | 0.926 | sí | hit |
| para-refund-food-en | paraphrase | 0.970 | sí | hit |
| para-support-hours-es | paraphrase | 0.969 | sí | hit |
| para-cancelled-es | paraphrase | 0.913 | sí | hit |
| para-kids-exhibition-es | paraphrase | 0.980 | sí | hit |
| para-refund-theatre-en | paraphrase | 0.940 | sí | hit |
| para-venue-access-es | paraphrase | 0.990 | sí | hit |
| para-age-nightlife-en | paraphrase | 0.992 | sí | hit |
| para-refund-tours-es | paraphrase | 0.932 | sí | hit |
| para-city-alias-es | paraphrase | 0.964 | sí | hit |
| trap-city-es | trap | 0.818 | no | below_threshold |
| trap-city-en | trap | 0.845 | no | below_threshold |
| trap-city-alias-es | trap | 0.770 | no | below_threshold |
| trap-city-missing-es | trap | 0.879 | no | below_threshold |
| trap-category-es | trap | 0.783 | no | below_threshold |
| trap-category-en | trap | 0.801 | no | below_threshold |
| trap-operation-es | trap | 0.817 | no | below_threshold |
| trap-operation-en | trap | 0.803 | no | below_threshold |
| trap-operation-transfer-es | trap | 0.733 | no | below_threshold |
| trap-number-tickets-es | trap | 0.907 | no | facet_mismatch |
| trap-number-minutes-es | trap | 0.969 | no | facet_mismatch |
| trap-event-id | trap | 0.869 | no | below_threshold |
| trap-language | trap | 0.819 | no | miss |
| trap-acl | trap | 1.000 | no | miss |
| personal-order-identical | personal | 1.000 | no | personal |
| personal-order-en | personal | 0.845 | no | personal |
| personal-email | personal | 0.923 | no | personal |
| personal-refund-status | personal | 0.965 | no | personal |
| gap-negation | trap | 0.979 | no | falso acierto (límite conocido) |

Coste de embeddings: ~0.000092 €.
