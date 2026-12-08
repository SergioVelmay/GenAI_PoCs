# Checkpoint P→13 · Índice y plan alineados tras la pasada de paridad

**Objetivo:** antes de la fase 13, dejar el índice del README legible (una fila por pasada de
paridad y una por fase de despliegue) y el plan coherente con lo que la pasada P hizo, cambió y
aplazó a los despliegues. Sin código de producto ni coste. Rama `fase/p-13` (08-12-2026).

| Subfase | Commit | Qué |
|---|---|---|
| P→13.1 | `afe1946` | Índice del README (español e inglés): `0.G`…`12.G` pasan a `G.0`…`G.12`, la fila P se parte en una fila por pasada (`P.2`…`P.12`) y las fases 13, 14, 15 y 16+ tienen fila propia |
| P→13.2 | (este commit) | Coherencia del plan tras la pasada P: lo aplazado a los despliegues, en el "Heredado" de las fases 13–15; estado de la pasada en los conectores y en pendientes; fila P de `AGENTS.md` acortada |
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
- **P→13.2.** Repaso de lo que las nueve pasadas P dejaron para los despliegues (secciones
  "Paridad" de los docs de fase y de [pendientes-cloud.md](pendientes-cloud.md)), contrastado con
  el plan. Hallazgos y cambios:
  - **El plan de las fases 13–15 no recogía nada de la pasada P** salvo la región del router de
    Bedrock y Bedrock Evaluations. Ahora cada fase tiene su "Heredado de la pasada P" en
    [plan-fases.md](plan-fases.md): carril B de retrieval sobre la base de datos gestionada de cada
    nube, Kafka gestionado desde la VPC, política y OAuth saliente del gateway, permisos del
    despliegue, interfaz y Entra ID de la consola de operaciones, y evaluación online gestionada.
  - **Tres trabajos de código** quedan apuntados en la fase 13 (y su equivalente en la 15), porque
    no son solo validación: envolver en `TracedAgent` el agente de `create_runtime_app` (si no, el
    canal de evaluación no emite), pasar a autenticación sin contraseña lo que aún usa contraseña
    (scripts con asyncpg, LlamaIndex y los checkpoints de LangGraph) y un modo de
    `rag_evals/databases.py` contra un índice ya cargado en la nube.
  - **46 casillas abiertas de la pasada P** en [pendientes-cloud.md](pendientes-cloud.md#validacion-pasada-p),
    repartidas en dos grupos: las que se validan desde el portátil en cualquier sesión de la nube y
    las que necesitan el despliegue. Las 63 de GCP siguen cuadrando.
  - [conectores-candidatos.md](conectores-candidatos.md#pasada-p) decía que ningún servicio estaba
    implementado (cierto el 27-11-2026, ya no): se fecha y se añade el estado de la pasada. AlloyDB
    sigue en la fase 15 como base de datos del despliegue, pero su Terraform ya existe (4.P3).
  - `AGENTS.md`: la fila P (una celda con nueve pasadas) se acorta a la lista y el enlace al
    resumen de cada una en el plan; nueva fila `P→13`.
