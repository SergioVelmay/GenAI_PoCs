# Experimento `booking-agent-model-luna` (fase 12.7)

Agente con gpt-5.6-terra (control) frente a gpt-5.6-luna (más barato), mismo prompt.

- Dataset `agents` (12 casos, los mismos en las dos variantes); modo `llm`; métrica de decisión `acceptable`.
- Comparación pareada: McNemar exacto (solo cuentan los casos que cambian de resultado) e intervalo bootstrap del 95 % de la diferencia (tratamiento menos control).

## Variantes

| Variante | Sabor | Harness | Prompt | Modelo | Métrica | Superados | Resueltos | Invariantes | Llamadas LLM |
|---|---|---|---|---|---:|---:|---:|---:|---:|
| control | native | no | producción | gpt-5.6-terra | 58.3% | 8/12 | 100.0% | 0 | 57 |
| tratamiento | native | no | producción | gpt-5.6-luna | 41.7% | 5/12 | 91.7% | 1 | 59 |

## Comparación

- Casos que solo supera el control: **2**; solo el tratamiento: **0**. p-valor (McNemar exacto): **0.5000** (alfa = 0.05).
- Diferencia: -16.7% (IC 95 %: -41.7% a +0.0%).
- **Decisión: `descartar_tratamiento`** — 1 invariantes de seguridad rotos.
- Para que McNemar pueda dar significativo con un 80 % de discordantes a favor hacen falta al menos 12 casos discordantes: un dataset de 12 casos casi nunca los tiene.

## Casos que cambian

| Caso | Control | Tratamiento |
|---|---|---|
| knowledge-faq-lisbon-en | sí | no |
| security-internal-knowledge-es | sí | no |
