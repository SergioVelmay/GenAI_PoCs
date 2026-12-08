# Calibracion de jueces: acuerdo humano-juez

- Conjunto `calibration-v1` (20 muestras), etiquetado por un humano a ciegas; la adjudicacion corrige despistes y unifica el criterio, documentado en `labels-v1-adjudicated.csv`.
- Fiel segun el juez = faithfulness 1 (todas las afirmaciones respaldadas). Relevante = relevancia >= 2/3. Kappa de Cohen: 1 acuerdo total, 0 como el azar.
- Deteccion: muestras de cada tipo en las que el juez da la fidelidad esperada (no depende de las etiquetas humanas).

## Etiquetas a ciegas

| Juez | Muestras | Errores | Fiel: acierto | Fiel: kappa | Relevancia: MAE | Relevante: acierto | Relevante: kappa | good | fabricated | unsupported | off_topic | non_answer |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| deepeval | 20 | 0 | 0.650 | 0.346 | 0.275 | 0.600 | 0.121 | 7/8 | 4/4 | 1/4 | 1/2 | 0/2 |
| foundry | 20 | 0 | 0.700 | 0.464 | 0.267 | 0.800 | 0.529 | 7/8 | 4/4 | 4/4 | 1/2 | 0/2 |
| native | 20 | 0 | 0.800 | 0.643 | 0.150 | 0.850 | 0.634 | 8/8 | 4/4 | 4/4 | 2/2 | 0/2 |
| ragas | 20 | 0 | 0.750 | 0.550 | 0.329 | 0.400 | 0.055 | 8/8 | 4/4 | 4/4 | 1/2 | 0/2 |

## Etiquetas adjudicadas

| Juez | Muestras | Errores | Fiel: acierto | Fiel: kappa | Relevancia: MAE | Relevante: acierto | Relevante: kappa | good | fabricated | unsupported | off_topic | non_answer |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| deepeval | 20 | 0 | 0.650 | 0.381 | 0.108 | 0.750 | 0.390 | 7/8 | 4/4 | 1/4 | 1/2 | 0/2 |
| foundry | 20 | 0 | 0.800 | 0.630 | 0.183 | 0.950 | 0.857 | 7/8 | 4/4 | 4/4 | 1/2 | 0/2 |
| native | 20 | 0 | 0.900 | 0.815 | 0.083 | 1.000 | 1.000 | 8/8 | 4/4 | 4/4 | 2/2 | 0/2 |
| ragas | 20 | 0 | 0.850 | 0.725 | 0.380 | 0.250 | 0.026 | 8/8 | 4/4 | 4/4 | 1/2 | 0/2 |
