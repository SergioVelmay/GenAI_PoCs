# Checkpoint P→13 · Índice y plan alineados tras la pasada de paridad

**Objetivo:** antes de la fase 13, dejar el índice del README legible (una fila por pasada de
paridad y una por fase de despliegue) y el plan coherente con lo que la pasada P hizo, cambió y
aplazó a los despliegues. Sin código de producto ni coste. Rama `fase/p-13` (08-12-2026).

| Subfase | Commit | Qué |
|---|---|---|
| P→13.1 | (este commit) | Índice del README (español e inglés): `0.G`…`12.G` pasan a `G.0`…`G.12`, la fila P se parte en una fila por pasada (`P.2`…`P.12`) y las fases 13, 14, 15 y 16+ tienen fila propia |
| P→13.2 | pendiente | Coherencia del plan tras la pasada P (`plan-fases.md`, `conectores-candidatos.md`, `pendientes-cloud.md`, `AGENTS.md`) |
| Cierre | pendiente | Este doc completo, preguntas y respuestas y estado |

## 1. Qué se construyó

- **P→13.1.** En la columna Fase del índice, las pasadas se nombran **bloque.fase**: `G.0`,
  `G.2`…`G.12` y `P.2`, `P.3`…`P.12`, ordenadas por número de fase (no por orden de
  implementación: la pasada P se hizo en el orden 2, 5, 6, 7, 8, 9, 12, 3, 4). Solo aparecen los
  números que existen: la fase 1 no tuvo pasada GCP propia (la cubrió la 0.G) y las fases 0, 1, 10
  y 11 no tuvieron pasada de paridad. Los docs de fase conservan sus secciones y anclas `N.G` y
  `N.P` (el texto de los enlaces de la columna Doc sigue igual). La fila "13–16+" se separa en
  cuatro filas, cada una enlazada a su sección de [plan-fases.md](plan-fases.md).
  `AGENTS.md` conserva una fila por pasada (`G` y `P`): ya tiene la columna GCP y se carga en cada
  sesión.
