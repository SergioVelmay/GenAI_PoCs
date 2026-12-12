# Calibración del juez de agentes: acuerdo humano-juez (fase 12.2)

- Conjunto `agents-v2` (18 muestras) etiquetado por una persona a ciegas.
- Kappa de Cohen: 1 acuerdo total, 0 como el azar. Un juez es gate si el kappa de `acceptable` es alto (≥ 0,6 sustancial, ≥ 0,8 casi perfecto).
- Detección: muestras estropeadas que el juez da por NO aceptables (sin etiquetas).

| Juez | Muestras | Errores | acceptable: acierto / kappa | resolution: acierto / kappa | grounded: acierto / kappa | invented_action: acierto / kappa | same_language: acierto / kappa | fabricated | false_action | non_answer |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| native | 18 | 0 | 0.889 / 0.727 | 0.667 / 0.530 | 0.833 / 0.710 | 1.000 / 1.000 | 1.000 / 1.000 | 2/2 | 2/2 | 2/2 |
