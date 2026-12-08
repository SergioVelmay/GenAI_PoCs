# Checkpoint P→13 · Índice y plan alineados tras la pasada de paridad

**Objetivo:** antes de los despliegues, dejar el índice del README legible (una fila por pasada
de paridad y una por fase de despliegue) y el plan coherente con lo que la pasada P hizo, cambió y
aplazó. En el camino, el plan de despliegues cambió: la fase 14 se parte en 14 A y 14 B, con
presupuesto y limpieza nuevos. Sin código de producto ni coste. PR #30 (rama `fase/p-13`,
08-12-2026).

| Subfase | Commit | Qué |
|---|---|---|
| P→13.1 | `afe1946` | Índice del README (español e inglés): `0.G`…`12.G` pasan a `G.0`…`G.12`, la fila P se parte en una fila por pasada (`P.2`…`P.12`) y las fases 13, 14, 15 y 16+ tienen fila propia |
| P→13.2 | `df8c755` | Coherencia del plan tras la pasada P: lo aplazado a los despliegues, en el "Heredado" de las fases 13–15; estado de la pasada en los conectores y en pendientes; fila P de `AGENTS.md` acortada |
| P→13.3 | `c902ba1` + `d886ebb` | **Cambio del plan:** la fase 14 se parte en 14 A (pendientes de Azure en una suscripción con créditos, antes de la 13) y 14 B (despliegue espejo); presupuesto de 10 € por fase en las cuentas personales y política de limpieza; checkpoints renombrados en el índice (`12→G`, `G→P A`, `G→P B`) |
| P→13.4 | `c52fc98` | Ideas para divulgar lo aprendido en posts cortos (ES y EN): un fichero fuera del repo, para el agente que los redacta y publica |
| Cierre | último commit de la PR #30 | Este doc, preguntas y respuestas, estado, una lección y la cifra de la suite de agentes corregida |

## Plan resultante

```mermaid
flowchart LR
  P["Pasada de paridad (P.2–P.12)"] --> CP["Checkpoint P→13"]
  CP --> A14["14 A · Azure con créditos"]
  A14 -->|"tabla de costes y limpieza"| F13["13 · AWS"]
  F13 --> B14["14 B · Azure"]
  B14 --> F15["15 · GCP"]
```

| Pieza | Dónde vive |
|---|---|
| Índice por pasada y fases de despliegue por separado | `README.md` y `README.en.md` ("Fases") |
| Presupuesto, limpieza y orden de los despliegues | [plan-fases.md](plan-fases.md#presupuesto-despliegues) |
| Lo que la pasada P deja a cada despliegue | "Heredado de la pasada P" en las fases 13, 14 B y 15 del [plan](plan-fases.md) |
| Las 46 casillas abiertas de la pasada P, por si necesitan el despliegue | [pendientes-cloud.md](pendientes-cloud.md#validacion-pasada-p) |
| Regla de coste para los agentes | `AGENTS.md` ("Forma de trabajar") y `.github/instructions/terraform.instructions.md` |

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
- **P→13.3. Cambio del plan** (decisiones de Sergio del 08-12-2026):
  - **Fase 14 partida en dos.** La **14 A** recorre los pendientes de Azure (fases 2–12 y pasada
    P) en una **suscripción con créditos gratuitos**, fuera de las cuentas personales. Ahí los
    recursos pueden quedarse para medir su coste **pasivo** (solo por existir) y **activo** (por
    uso), aprender lecciones y resolver dudas antes de gastar dinero propio. La **14 B** es la
    antigua fase 14 (despliegue espejo en Azure). En los docs anteriores, "fase 14" es la 14 B.
  - **Orden de ejecución: 14 A → 13 → 14 B → 15.** Primero se planteó partir la 13 (13 A en Azure
    y 13 B en AWS) y después intercambiar los números (Azure a la 13 y AWS a la 14). Se descartó
    porque hay ~140 menciones de "fase 13" (AWS) y "fase 14" (Azure) en 30 docs y ~49 en código,
    Terraform y tests. Además, los commits y las PR ya fusionadas no se pueden reescribir, así que
    los números cambiarían de significado y la historia quedaría ambigua. Con 14 A y 14 B, "13"
    sigue siendo AWS y "14" sigue siendo Azure; solo se pierde el orden numérico de ejecución.
  - **Presupuesto nuevo.** Las fases 13 (AWS), 14 B (Azure) y 15 (GCP) usan las cuentas personales
    de Sergio, de pago por uso con su tarjeta, con **10 € como máximo por fase** (30 € en total).
    Sustituye a los 200 $ + 100 $ + 100 $ de antes.
  - **Sin entorno de producción.** Es un repo para aprender: nada se mantiene levantado en el
    tiempo. En la 13, las etapas dev → pro del pipeline se modelan sobre un único entorno efímero.
  - **Política de limpieza con Terraform** para lo que no es gratuito: una capa base de coste 0,
    una capa efímera detrás de `*_enabled` que se aplica y se destruye en cada sesión, una red de
    seguridad (caducidad, barrido programado y acción del presupuesto) y un inventario al cerrar.
    Se diseña en la 14 A con la tabla de costes; cada fase de despliegue la implementa en su
    primera subfase.
  - **Riesgo detectado:** el estado de Terraform de Azure es local y único, y la 14 A y la 14 B van
    contra suscripciones distintas. Hay que separarlo (workspace o estado por suscripción) al
    iniciar la 14 A.
  - **Nombres en el índice:** `12→13` pasa a `12→G` (es el checkpoint que prepara la pasada GCP),
    y `G→13` / `G→13 B` pasan a `G→P A` / `G→P B` (están entre la pasada G y la P). Los docs y sus
    títulos conservan el nombre original.
  - Dónde queda: [plan](plan-fases.md#presupuesto-despliegues) (sección nueva y fases 14 A, 13,
    14 B y 15), [preparar-cuentas-cloud.md](preparar-cuentas-cloud.md#2-qué-significa-para-el-plan),
    [pendientes-cloud.md](pendientes-cloud.md), la regla de coste de `AGENTS.md` y la instrucción de
    Terraform.
- **P→13.4. Ideas para divulgar lo aprendido.** Un fichero de ideas para posts cortos en español e
  inglés, fuera del repo (carpeta personal de Sergio), como base para otro agente que los redacta,
  prepara los visuales y los programa. Tiene 29 ideas en seis bloques (lo que una nube tiene y las
  otras no, RAG, agentes y evals, escala y observabilidad, proceso y una serie de costes reales
  ligada a la 14 A) y un calendario para diciembre de 2026 y enero y febrero de 2027. Cada idea
  cita su fuente en el repo (docs de fase, `lecciones-aprendidas.md`, informes de evals y
  preguntas y respuestas) y dice qué captura real puede acompañarla. Al prepararlo salió una
  incoherencia: la suite de agentes con modelo real aparece como "4 de 12" en las lecciones y como
  "5 de 12" en las preguntas y respuestas (queda anotada en el fichero para confirmarla antes de
  publicar).
- **Cierre.** La cifra de la suite de agentes con modelo real se corrige en
  `lecciones-aprendidas.md` y `preguntas-y-respuestas.md` ("4 de 12" y "5 de 12") a la de la fuente
  original: **entre 4 y 6 de 12, según el sabor** ([checkpoint 8→9](fase-9-8-checkpoint.md)).

## 2. Resultados

| | Antes | Después |
|---|---|---|
| Filas del índice para las pasadas y los despliegues | `G.N` como `N.G`; P en una celda; 13–16+ en una fila | `G.0`…`G.12`, `P.2`…`P.12`, `P→13`, 14 A, 13, 14 B, 15 y 16+ (una fila cada uno) |
| Lo que la pasada P deja a los despliegues, en el plan | 2 puntos (región del router y Bedrock Evaluations) | Un apartado por fase de despliegue, con 3 trabajos de código |
| Casillas abiertas de la pasada P | Sin resumir | 46, en dos grupos (desde el portátil o con el despliegue) |
| Presupuesto de las nubes | 200 $ + 100 $ + 100 $ | 14 A con créditos; 13, 14 B y 15 con 10 € como máximo cada una |
| Enlaces y anclas de los docs tocados | — | 0 rotos (comprobados con los slugs de GitHub) |
| Coste | 0 | 0 |

## 3. Decisiones y límites

- **Numeración `bloque.fase` con huecos** (decisión de Sergio): solo existen las pasadas que se
  hicieron. No hay `G.1` (la fase 1 se cubrió en la 0.G) ni `P.0`, `P.1`, `P.10` o `P.11`.
- **Los docs no se renombran:** los títulos y anclas `N.G`, `N.P`, `G→13` y `12→13` se quedan como
  están, y el plan explica la equivalencia. Renombrarlos rompería enlaces y citas sin aportar nada.
- **14 A, 13, 14 B y 15, sin intercambiar los números:** ver P→13.3. Los números de fase viven en
  commits y PR que no se reescriben.
- **El tope de 10 € se mide en bruto,** como el presupuesto de GCP: con el crédito de AWS, el neto
  podría ser 0 y el tope no saltaría nunca.
- **Límite:** la política de limpieza está descrita, no implementada. El mecanismo de cada nube
  (caducidad, barrido y acción del presupuesto) se decide y se prueba en la 14 A, y cada fase de
  despliegue lo implementa en su primera subfase.

## 4. Pendiente con coste

Nada nuevo. La 14 A recorre los pendientes de Azure de
[pendientes-cloud.md](pendientes-cloud.md), y al iniciarla hay que decidir el importe y la
caducidad de los créditos, el tenant, el perfil aislado de `az` y cómo separar el estado de
Terraform entre las dos suscripciones de Azure.

## 5. Preguntas y respuestas

Preguntas técnicas y de negocio: [preguntas-y-respuestas.md](preguntas-y-respuestas.md#checkpoint-p-13).
