# Conversación larga: compactación propia frente a Foundry Agent Service

- 14 turnos: dato personal, 12 preguntas de conocimiento y la pregunta final sobre el dato. Modelo `gpt-5.6-terra` en ambos.

| Sabor | Llamadas | Tokens entrada | Cacheados | Tokens salida | Compactaciones | Coste € | Recuerda el dato |
|---|---:|---:|---:|---:|---:|---:|---|
| native (compactación propia) | 39 | 168234 | 152301 | 1523 | 1 | 0.0733 | no |
| foundry (conversation del servicio) | 45 | 229900 | 220202 | 1805 | 0 | 0.0774 | sí |

## Tokens de entrada por turno

| Turno | native (compactación propia) | foundry (conversation del servicio) |
|---:|---:|---:|
| 1 | 1486 | 1405 |
| 2 | 5149 | 4960 |
| 3 | 6430 | 6260 |
| 4 | 7705 | 7544 |
| 5 | 8980 | 8828 |
| 6 | 10258 | 10115 |
| 7 | 11543 | 11409 |
| 8 | 13093 | 17892 |
| 9 | 15128 | 21615 |
| 10 | 17195 | 25148 |
| 11 | 19180 | 28710 |
| 12 | 21145 | 40383 |
| 13 | 23200 | 36065 |
| 14 | 7742 | 9566 |

## Respuesta final

- **native (compactación propia)**: No me has indicado tu nombre. Me dijiste que viajarás a **Lisboa** en noviembre.
- **foundry (conversation del servicio)**: Te llamas **Ana** y me dijiste que viajas a **Lisboa** en noviembre.
