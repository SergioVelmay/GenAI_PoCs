# Conversación larga: compactación propia frente a Foundry Agent Service

- 14 turnos: dato personal, 12 preguntas de conocimiento y la pregunta final sobre el dato. Modelo `gpt-5.6-terra` en ambos.

| Sabor | Llamadas | Tokens entrada | Cacheados | Tokens salida | Compactaciones | Coste € | Recuerda el dato |
|---|---:|---:|---:|---:|---:|---:|---|
| native (compactación propia) | 39 | 167723 | 151908 | 1481 | 1 | 0.0726 | sí |
| foundry (conversation del servicio) | 38 | 170053 | 161630 | 1604 | 0 | 0.0623 | sí |

## Tokens de entrada por turno

| Turno | native (compactación propia) | foundry (conversation del servicio) |
|---:|---:|---:|
| 1 | 1486 | 1405 |
| 2 | 5123 | 4956 |
| 3 | 6410 | 6283 |
| 4 | 7688 | 7620 |
| 5 | 8966 | 8942 |
| 6 | 10247 | 10254 |
| 7 | 11535 | 11572 |
| 8 | 13082 | 13258 |
| 9 | 15097 | 15357 |
| 10 | 17147 | 17438 |
| 11 | 19113 | 19506 |
| 12 | 21063 | 21539 |
| 13 | 23081 | 23611 |
| 14 | 7685 | 8312 |

## Respuesta final

- **native (compactación propia)**: Te llamas **Ana** y me dijiste que viajarás a **Lisboa**.
- **foundry (conversation del servicio)**: Te llamas **Ana** y me dijiste que viajas a **Lisboa** en noviembre.
