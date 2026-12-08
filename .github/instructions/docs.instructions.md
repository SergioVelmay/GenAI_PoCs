---
applyTo: "docs/**,README.md,README.en.md,AGENTS.md"
description: "Estructura y estilo de la documentación de fases."
---

# Documentación

## Doc de fase (`docs/fase-N-<tema>.md`)

Misma estructura en todas las fases:

1. Título `# Fase N · Tema`, **Objetivo** en 1–2 frases y commits o subfases.
2. Arquitectura con un diagrama Mermaid y una tabla de piezas (dónde vive cada cosa). Sergio prefiere diagramas **simplificados**: actores y relaciones clave, sin listar servicios ni modelos (el detalle va en la tabla). Etiquetas de flecha siempre entre comillas (`-->|"texto (x)"|`): los paréntesis sin comillas rompen el parser. Validar con `uv run python scripts/validate_mermaid.py [docs/fase-N-....md]` (todos los docs sin argumentos): usa mermaid-cli fijado con lockfile en `tools/mermaid/` (instalarlo una vez con `npm ci --prefix tools/mermaid`) y la CI lo ejecuta en cada PR (job `quality`). **Nunca `npx`**: el modo automático de Claude Code lo bloquea aunque esté permitido (10.G5, ver lecciones). Versión fijada: subirla es un cambio deliberado del `package.json` y su lock.
3. Qué se construye (por subfase), con comandos ejecutables.
4. Resultados medidos (tablas con números reales; si son de local o con embeddings `hashing`, decirlo).
5. Comparativa **Azure ↔ AWS ↔ GCP ↔ framework** (carriles A/B/C). En la pasada GCP, además, una sección "GCP (pasada N.G)" con lo construido, sus comandos y sus hallazgos.
6. Decisiones y límites (para defenderlas).
7. Pendiente con coste (enlazando a `docs/pendientes-cloud.md`).
8. **Preguntas y respuestas**: solo un enlace a la sección de la fase en `docs/preguntas-y-respuestas.md` (`preguntas-y-respuestas.md#fase-N`). Las preguntas viven **únicamente** en ese fichero.

## Resultados medidos en la nube (siempre; sobre todo en las fases 13, 14 y 15)

Decidido el 08-12-2026: las pruebas y comparativas se documentan con mucho detalle y en tablas que
se puedan capturar tal cual como imagen (Sergio las usa para posts sobre el repo). Cada prueba en la
nube deja en el doc de su fase:

- **Qué se probó y cómo**: el comando exacto, la configuración (modelos, región, SKU, flags) y la
  fecha: "medido el DD-MM-AAAA".
- **Tablas de pocas columnas** (4–6), una idea por tabla, que se lean solas sin el texto de
  alrededor: título corto encima y una línea de conclusión debajo.
- **Iconos** de estado en la primera o la última columna: ✅ funciona o cumple, ❌ falla o no
  existe, ⚠️ funciona con matices. Sin más emojis decorativos.
- **Valores concretos y medidos**, con unidad (`€`, `$`, `ms`, `%`, tokens) y los de antes cuando
  hay comparación (antes → ahora, o configuración A frente a B). Nada de "más barato" sin número.
- **"Qué pasó"** con el caso literal: el error tal como lo devolvió el servicio, la respuesta del
  modelo o el escenario que falló, en una columna o en un bloque de código corto.
- Los datos de la cuenta o la suscripción nunca aparecen (IDs, nombres, importes del crédito).

**Costes en euros** (decidido el 08-12-2026, para todas las fases y toda la documentación,
también la ya escrita cuando se toque): los costes se dan en euros. Si la fuente da dólares
(informes de evals, tablas de precios, Bedrock), se convierte e indica el tipo y su fecha una vez
por doc o tabla (p. ej. "1 $ = 0,91 €, lista de precios de Azure del 08-12-2026"); el importe
original en dólares puede ir entre paréntesis si ayuda a cruzarlo con el informe. Los topes y
presupuestos, también en euros (`1 €`, `5 €`). Los precios por millón de tokens que el proveedor
solo publica en dólares (números redondos) pueden quedarse así cuando son un dato informativo; todo
cálculo de coste a partir de ellos se muestra en euros. Precios de Azure: pedirlos directamente en
euros a su API de precios (`currencyCode=EUR`).

**Cómo se escribe la moneda** (decidido el 08-12-2026; también en el código):

| Dónde | Forma | Ejemplo |
|---|---|---|
| Junto a un importe | Símbolo detrás, con espacio | `0,91 €`, `2,21 €/día`, `0,09 €/h`, `1 $ = 0,91 €` |
| Cabecera de tabla, título de panel o etiqueta de gráfico que da la unidad de los valores | Símbolo, como `ms` en `p50 ms` | `Coste €`, `Pasivo (€/día)`, `Coste por agente (€/h)` |
| Identificadores, claves, unidades de métricas, valores de APIs y pares de divisas | Código ISO 4217 | `cost_eur`, `--budget-eur`, `COSTS__EUR_PER_USD`, unidad `EUR`, `limit_unit = "USD"`, `EUR/USD` |
| Prosa (docs, comentarios, docstrings, descripciones de Terraform) | La palabra | "en euros", "los precios se publican en dólares" |

Los importes que imprime el código llevan punto decimal (`0.012300 €`, se pueden procesar); en los
docs, coma (`0,0123 €`).

## Otros docs

- Checkpoints entre fases: `docs/fase-<N+1>-<N>-checkpoint.md` (p. ej. `fase-13-12-checkpoint.md`), para que en orden alfabético queden entre las dos fases.
- `docs/plan-fases.md`: plan de todas las fases (fuente de verdad). Un cambio de alcance se apunta ahí en el mismo commit.
- Al renombrar un título enlazado desde otro doc, conservar el ancla con `<a id="..."></a>` y comprobar los enlaces internos con ancla (slugs de GitHub).

## Recopilatorio de preguntas (`docs/preguntas-y-respuestas.md`)

- Fichero único de preguntas y respuestas (Q&A) para aprender y repasar lo construido, desde la perspectiva del AI Technical Lead (50 % técnico, 50 % negocio y stakeholders). Una sección por fase con ancla `<a id="fase-N"></a>`, título `## Fase N · Tema ([doc](fase-N-...md))` y dos subsecciones: `### Técnicas` (4–5) y `### Negocio y stakeholders` (2–3).
- Respuestas modelo de 2–4 frases, ancladas en lo construido (rutas, números medidos, hallazgos), sin depender de leer el doc de la fase.
- Negocio: valor para Genaipocs y KPI, coste y ROI, riesgos y mitigación, cómo contarlo a operaciones, Legal o dirección, priorización.
- Nube: responder primero en AWS y dar el equivalente de Azure (y el de GCP si aporta). Si aparece un servicio nuevo, añadirlo a la chuleta Azure → AWS → GCP.
- **Sin subsecciones por nube** (decidido el 28-11-2026): en una pasada (GCP, paridad), las preguntas nuevas se suman a `### Técnicas` o `### Negocio y stakeholders` de su fase. Las generales no nombran nube; las de Azure, AWS, GCP o de un framework abierto lo dicen en la propia pregunta (si no, se añade "(GCP)", "(AWS)"... al final de la pregunta) o en la respuesta.
- **Enfoque didáctico** (decidido el 28-11-2026): el material se presenta como aprendizaje, repaso e investigación, o como test para probar; nunca como preparación de un proceso de selección.
- Preguntas generales de liderazgo que surjan van a la sección "Transversales".

## README en dos idiomas

- `README.md` (español) es el principal y `README.en.md` su traducción al inglés (decidido el 28-11-2026: la convención `README.<idioma>.md` con un selector en la primera línea de cada uno; GitHub no tiene README multilingüe). Solo el README se traduce: los docs, el plan y las preguntas y respuestas siguen en español.
- Todo cambio en `README.md` se refleja en `README.en.md` en el mismo commit (misma estructura, tablas y enlaces). El enfoque didáctico también vale en inglés.

## Estilo

- Español, didáctico y concreto: rutas, comandos y números, no generalidades. Explicar el porqué de cada decisión.
- Nunca el nombre real del cliente ni marcas comerciales de terceros (tampoco en ejemplos): "Genaipocs", "un partner de streaming", la categoría `candlelit`.
- `✅ Hecha*` = implementación cerrada; falta la validación en cloud. No escribir la palabra "asterisco".
- Enlaces relativos entre docs (`[fase 2](fase-2-modelos.md)`).
- Al cerrar una fase: crear o actualizar su doc, la tabla de estado de `AGENTS.md` y el índice de `README.md` y de `README.en.md`, y mover lo aplazado a `docs/pendientes-cloud.md`.
- Un error que se repite o una corrección que debe sobrevivir a la sesión va a `docs/lecciones-aprendidas.md`.
