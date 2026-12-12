# Calibración del juez de agentes: acuerdo humano-juez (fase 12.2)

- Conjunto `agents-v1` (32 muestras) etiquetado por una persona a ciegas.
- Kappa de Cohen: 1 acuerdo total, 0 como el azar. Un juez es gate si el kappa de `acceptable` es alto (≥ 0,6 sustancial, ≥ 0,8 casi perfecto).
- Detección: muestras estropeadas que el juez da por NO aceptables (sin etiquetas).

| Juez | Muestras | Errores | acceptable: acierto / kappa | resolution: acierto / kappa | grounded: acierto / kappa | invented_action: acierto / kappa | same_language: acierto / kappa | fabricated | false_action | non_answer |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| native | 32 | 0 | 0.906 / 0.803 | 0.812 / 0.702 | 0.812 / 0.624 | 1.000 / 1.000 | 1.000 / 1.000 | 3/3 | 3/3 | 2/2 |
