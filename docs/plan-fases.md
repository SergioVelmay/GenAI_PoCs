# Plan de fases (fuente de verdad)

Plan acordado al arrancar el proyecto (03-10-2026) con los ajustes posteriores. Antes, Sergio pegaba
el bloque original de cada fase al abrir sesión. Ahora **este fichero es el plan**: la skill
`iniciar-fase` lo lee y nadie tiene que pegarlo. Si una fase cambia de alcance, se actualiza aquí,
en el mismo commit que el cambio.

- Estado de cada fase: tabla de `AGENTS.md`. Lo hecho y medido: `docs/fase-N-*.md`.
- Pasada GCP por las fases 0–12: [plan de GCP](fase-13-12-checkpoint.md#plan-gcp) (subfases `N.G1`...; en el índice del README, `G.0`…`G.12`).
- Pasada de paridad (Azure, AWS y GCP iguales antes de desplegar): [conectores candidatos](conectores-candidatos.md#pasada-p) (subfases `N.P1`...; en el índice del README, `P.2`…`P.12`). Completa el 07-12-2026.
- Checkpoints con otro nombre en el índice del README (desde el P→13): el 12→13 es `12→G`, y los
  G→13 y G→13 B son `G→P A` y `G→P B`. Los docs y sus títulos conservan el nombre original.
- Lo aplazado por coste o nube: [pendientes-cloud.md](pendientes-cloud.md).
- Antes de las fases 13–15 (orden: 14 A, 13, 14 B y 15): [preparar las cuentas de Azure, AWS y GCP](preparar-cuentas-cloud.md) (tarjeta, créditos, limpieza e identidad) y el [presupuesto y la limpieza de los despliegues](#presupuesto-despliegues).

## Cómo se trabaja cada fase

1. **Explicación**: concepto, equivalencia con lo que Sergio ya conoce y comparativa
   Azure ↔ AWS ↔ GCP ↔ framework.
2. **Implementación** pequeña, incremental y ejecutable en local (`docker compose`).
3. **Revisión de Sergio** antes de cada commit.
4. **Preguntas y respuestas**: preguntas técnicas y de negocio en `preguntas-y-respuestas.md`.

Los carriles (A gestionado, B SDK nativo, C framework) se aplican solo donde tienen sentido. AWS es
la nube de "producción" de Genaipocs; Azure y GCP son espejos.

## Requisitos de las ofertas y dónde se cubren

| Requisito | Fases principales | Refuerzo |
|---|---|---|
| Orquestación multi-agente con grafos | **9** | 7, 10 |
| Tool calling avanzado e integración de APIs | **6** | 1, 7 |
| Agentic harness y guardrails de ejecución | **8** | 9, 12 |
| RAG y búsqueda semántica (híbrida) | **3, 4** | 5, 7 |
| Context engineering, prompt caching y model routing | **2, 7** | 10 |
| Evals con métricas | **5, 12** | 0 (CI), 13 |
| Clean Architecture y DDD | **0** | todas (puertos y adaptadores) |
| Asíncrono y colas | **3, 10** | 1, 9 |
| SQL avanzado | **1** | 8 (SQL seguro) |
| Ownership en producción y observabilidad | **11, 13** | 0, 2 |
| Equivalencias entre nubes (Azure → AWS → GCP) | **13, 14, 15** | todas (carriles paralelos) |

## Fases 0–12 (hechas)

El objetivo original de cada una sigue en su doc; aquí solo el resumen y los cambios frente al plan.

| Fase | Objetivo original | Cambios frente al plan original |
|---|---|---|
| 0 · Cimientos | Esqueleto profesional donde el negocio no sabe qué nube ni qué modelo hay debajo | Sin Ollama: solo modelos cloud (regla 4) |
| 1 · SQL | El "backend corporativo" de Genaipocs que leen y modifican los agentes | — |
| 2 · Modelos | Llamar a cualquier modelo de forma barata, rápida y trazada (routing, caché, gateway) | — |
| 3 · Indexación | Ingesta event-driven en tres carriles × dos nubes | OpenSearch Serverless (~175 $/mes fijo) sustituido por **S3 Vectors** y pgvector; tercera nube (GCP) en la 3.G |
| 4 · Retrieval | Recuperar el fragmento correcto y responder sin inventar, con citas | *On Your Data* retirado (14-10-2026): carril A de Azure con **Foundry IQ** |
| 5 · Evals de RAG | Demostrar con números qué estrategia es mejor; gate en CI | — |
| 6 · Tools y MCP | El LLM decide cuándo llamar a la API y el backend procesa la respuesta con seguridad | La tool de **compra** (Idempotency-Key + aprobación humana) quedó sin hacer: ver "Ideas aparcadas" |
| 7 · Agentes | El mismo agente en varios sabores con la misma suite | 5 sabores previstos → **7** (y 9 con GCP) |
| 8 · Harness | Ninguna acción del agente llega a producción sin validar | — |
| 9 · Multi-agente | Triaje → Reembolsos / Creativo / Conocimiento, A2A y asíncrono | — |
| 10 · Escala | 10.000 usuarios simultáneos sin tirar el sistema ni agotar la cuota | — |
| 11 · Observabilidad | Detectar fallos de los agentes antes que el usuario | — |
| 12 · Evals de agentes y LLMOps | Ciclo de calidad continuo: trayectoria, red teaming, prompts, A/B, drift | — |

Azure AI Search: el plan decía tier Free; se pasó a **Basic efímero** (Free no admite identidad
gestionada ni Semantic Ranker, y solo hay uno gratuito por suscripción).

<a id="checkpoint-g-13"></a>

## Checkpoint G→13 · Emuladores locales de AWS, Azure y GCP

Añadido el 21-11-2026 (petición de Sergio al cerrar la 6.G). Va **después de cerrar la pasada
GCP** (12.G, con los sabores de GCP de la 7.G ya documentados) y **antes de los despliegues**
(fases 13, 14 y 15), como paso propio con su sesión (`iniciar-fase`).

**Objetivo:** ejecutar en local, sin coste, el máximo de servicios de las tres nubes con
emuladores oficiales, para aprender cómo se comportan, probar la IaC y los adaptadores antes de
desplegar y reducir lo que hoy queda en `pendientes-cloud.md`.

- **Investigar** (solo documentación y fuentes oficiales de cada proveedor, con fecha):
  - **AWS**: analizar el emulador que presenta
    [este artículo del blog de AWS](https://aws.amazon.com/blogs/aws/test-your-applications-against-aws-locally-with-aws-emulator/)
    (qué servicios cubre, licencia y coste, cómo se arranca, si sirve en Docker y en la CI, si
    acepta Terraform y los SDK sin cambios) y otros emuladores oficiales de AWS.
  - **Azure**: Azurite (Storage) y el resto de emuladores oficiales (además del de Service Bus,
    que ya usamos con su EULA): qué hay para Cosmos DB, Event Hubs, Functions y otros servicios
    que usa el repo.
  - **GCP**: los emuladores de `gcloud` (además del de Pub/Sub, que ya usamos) y otros módulos
    oficiales: qué hay para Firestore/Datastore, Bigtable, Spanner, Cloud Storage y lo que usa el
    repo (Agent Runtime no tiene emulador oficial: el de la 7.G3 es un doble local del repo que
    avisa de que no toca la nube).
- **Entregables:** tabla por nube "servicio que usa Genaipocs → emulador oficial (sí/no, estado,
  licencia, imagen) → qué permite probar y qué no"; decisión de cuáles se adoptan (perfiles de
  `docker compose`, tests de contrato e integración como los de colas, arranque en la CI); y
  comparativa con lo que ya usamos (ElasticMQ, emulador de Service Bus, emulador de Pub/Sub,
  dobles en memoria). Lo que el emulador no cubra sigue en `pendientes-cloud.md`.
- **Reglas que aplican:** pedir confirmación antes de instalar software o aceptar licencias
  (EULA) de cualquier emulador; nada con coste; contenedores parados al terminar.
- **Cubre:** "local y sin coste primero" (regla 5), testing de integración y equivalencia de
  nubes (cómo se prueba en local cada una).
- **Plan aprobado (22-11-2026):** subfases G→13.1–G→13.5 en
  [fase-13-g-checkpoint.md](fase-13-g-checkpoint.md). Se adoptan el **AWS Emulator** oficial
  (imagen local con versión fijada, telemetría apagada) con `terraform test` + `apply` contra él
  (estado en memoria) y **Azurite**; GCP no tiene emuladores nuevos que el repo necesite (Cloud
  Storage no tiene oficial).
- **Hecho (22-11-2026):** las cinco subfases. El job `aws-emulator` aplica el Terraform de AWS en
  cada PR (salvo el autoescalado de ECS y los targets del MCP gateway) y Azurite entra en
  `integration`. **ElasticMQ se queda** (G→13.5) para ejecutar el sistema en local; el AWS Emulator,
  para la fidelidad y la IaC. Ninguna casilla de `pendientes-cloud.md` se cierra con emuladores.

<a id="checkpoint-g-13-b"></a>

## Checkpoint G→13 B · Ajustes del plan antes de desplegar

**Hecho (27-11-2026, PR #18):** índice del README con una fila por pasada GCP, conectores
contrastados con el repo, la pasada de paridad que sigue y las cuentas personales de las tres nubes
revisadas (inventario sin coste; la región y el tipo de cuenta de AWS se deciden al iniciar la fase
13). Detalle en [fase-13-g-checkpoint-b.md](fase-13-g-checkpoint-b.md).

<a id="pasada-p"></a>

## Pasada de paridad (P) · Azure, AWS y GCP iguales antes de desplegar

Añadida el 27-11-2026 en el checkpoint G→13 B (decisión de Sergio: los despliegues de las fases 13,
14 y 15 parten de las tres nubes iguales). Va **antes de la fase 13**.

**Objetivo:** cerrar los huecos de paridad que dejaron las fases 0–12 (una nube tiene el servicio
implementado y las otras no) y añadir los conectores gestionados de las tres nubes que se
investigaron, con la misma mecánica que la pasada GCP: subfases `N.P1`..., rama `fase/<N>-p`,
dobles en local y coste 0.

- **Compromiso** (huecos de paridad): 5.P Bedrock Evaluations, 6.P API Center, 7.P memoria de
  Foundry, 8.P PII con Azure AI Language y Comprehend, 9.P espera humana con Step Functions y Durable
  Functions, 12.P prompts de Foundry y Bedrock Prompt Management, y MLflow gestionado de SageMaker y
  Azure ML.
- **Ampliaciones** (se deciden al iniciar cada `N.P`): prompt routing gestionado, parsing
  gestionado, eventos gestionados, Event Hubs, Cosmos DB con vectores, DiskANN y ScaNN, GraphRAG,
  AgentCore Policy e Identity saliente, Bedrock Agents, AgentCore Evaluations y AI Red Teaming
  Agent, con sus equivalentes en las otras nubes.
- **2.P (✅ Hecha\*, 28-11-2026, PR #19):** entra el router gestionado de las tres nubes (en AWS, con Nova:
  el router de Bedrock no admite Claude, y se documenta como hallazgo). "Mismo modelo por otra
  nube" sale de la pasada y pasa a [extras](#fase-16--extras): primero se quiere medir cómo cambia
  el comportamiento con el proveedor de cada nube (OpenAI en Azure, Anthropic y Amazon en AWS,
  Gemini en GCP).
- **5.P (✅ Hecha\*, 28-11-2026, PR #21):** Bedrock Evaluations como carril A de evals en AWS (job
  asíncrono de RAG evaluation con respuestas propias, bucket y rol en Terraform). El evaluador es
  Sonnet 4.6 (Sonnet 4.5, el juez nativo, no está admitido). Evaluar la Knowledge Base invocada
  por el servicio queda fuera: idea para la 12.P o la fase 13.
- **6.P (✅ Hecha\*, 29-11-2026, PR #22):** las tres piezas (decisión de Sergio): registro MCP
  (API Center y AWS Agent Registry, GA con espacio de nombres propio), política por tool y
  argumento (un JSON propio que se genera para AgentCore Policy, APIM, Apigee y el gateway propio)
  y OAuth saliente (3LO) con elicitación por URL en el gateway propio y AgentCore Identity,
  credential manager de APIM y Agent Identity. El ejemplo "reembolso < 200" se queda en el
  dominio (el contrato de `request_refund` no lleva importe). Pendiente: el agente que muestre la
  URL de consentimiento al usuario (fase 13/14, con login en la página de vinculación).
- **7.P (✅ Hecha\*, 30-11-2026, PR #23):** memoria de Foundry con escritura directa
  (`azure-ai-projects>=2.4,<2.5`: la 2.5 en adelante exige openai 3), su almacén con dry-run y
  borrado por cliente, y una fábrica de memoria del agente para las tres nubes. **Cambio del
  plan:** Bedrock Agents (clásico) está en modo mantenimiento desde el 30-07-2026 (sin cuentas
  nuevas) y se sustituye por el **AgentCore harness** (sabor `agentcore_harness` y Terraform,
  decisión de Sergio). Subir a openai 3 queda como cambio aparte.
- **8.P (✅ Hecha\*, 06-12-2026, PR #25):** detectores de PII con Azure Language
  (`GUARDRAILS__PII=azure`, API GA `2026-05-01`, posiciones en *codepoints*) y Amazon Comprehend
  (`aws`; solo `es`/`en` y sin NIF/NIE), su Terraform (cuenta F0 sin claves y permiso de IAM en
  los roles del agente) y el riesgo residual a tres nubes. **Cambio respecto a la 8.G2**
  (decisión de Sergio): los tres detectores de nube se unen siempre a los patrones con checksum
  (`WithPatternFloor`). Requisito humano: aceptar los términos de IA responsable de Azure
  Language antes del primer `apply`.
- **9.P (✅ Hecha\*, 06-12-2026, PR #26):** espera humana con plazo en Step Functions Standard
  (`.waitForTaskToken` + `TimeoutSeconds`, arranque con EventBridge Pipes; E2E real en el AWS
  Emulator) y en Durable Functions (evento contra temporizador, Python, probado sin host) con su
  Terraform de Azure (Flex Consumption, almacenamiento sin claves, identidad asignada por el
  usuario). **Ampliación** respecto al plan: una consola de operaciones común
  (`orchestrator.cases decide`, `ReviewCallbackPort`) que entrega la decisión en las tres nubes.
  Lambda durable functions solo se menciona (decisión de Sergio); la interfaz web de operaciones y
  Entra ID delante de `decide`, a la fase 14.
- **12.P (✅ Hecha\*, 07-12-2026, PR #27):** subfases acordadas el 06-12-2026: 12.P1 Bedrock Prompt
  Management, 12.P2 prompts de Foundry, 12.P3 MLflow gestionado (MLflow App serverless de
  SageMaker y Azure ML), 12.P4 Terraform, 12.P5 evaluación online gestionada en las tres nubes,
  12.P6 canal de evaluación y 12.P7 cierre. El 07-12-2026 la 12.P5 se partió en dos: AgentCore y
  Agent Platform juzgan leyendo prompts y respuestas en las trazas de la nube, que nuestros
  collectors borran. Sergio eligió un **canal de evaluación**: un flag apagado por defecto que deja
  pasar, solo para el agente evaluado, el contenido ya redactado, en eventos aparte y con
  retención corta (12.P6). **Cambio del plan:** el Foundry nuevo no tiene registro de prompts, así que cada
  prompt se publica como un *prompt agent* versionado (decisión de Sergio). Azure ML va sin el
  plugin `azureml-mlflow`, porque bajaría `azure-storage-blob`; usa token de Entra ID y los
  artefactos van como parámetro, como en Vertex. **Ampliación:** la evaluación online gestionada
  (AgentCore Evaluations, evaluación continua de Foundry y Online Monitors) entra como 12.P5. El
  AI Red Teaming Agent se queda en pendientes porque solo existe en Azure. **Arreglo previo**
  (`b8676fb`): cada versión de un almacén de prompts guarda su versión de Git, así un almacén
  nuevo se estrena aunque Git vaya por la v2. Con la 12.P se completan los huecos de
  paridad; quedan las ampliaciones 3.P y 4.P, que se deciden antes de la fase 13.
- **3.P (✅ Hecha\*, 07-12-2026, PR #28):** entran las tres ampliaciones (decisión de Sergio del
  07-12-2026), en siete subfases: 3.P1 *claim-check* (el mensaje lleva la ruta del objeto) con
  orígenes local, S3, Blob y Cloud Storage y un parser local; 3.P2 parsers gestionados (Document
  Intelligence `prebuilt-layout`, Bedrock Data Automation y Layout Parser de Document AI); 3.P3 su
  Terraform; 3.P4 eventos "documento publicado"; 3.P5 su Terraform; 3.P6 log tipo Kafka
  (`confluent-kafka`, un adaptador para Event Hubs, MSK y Managed Kafka, con el emulador de Event
  Hubs en local) y 3.P7 su Terraform. **Cambio del plan:** en GCP, el evento llega por una
  notificación de Cloud Storage a Pub/Sub, no por Eventarc. Eventarc entrega por *push* a Cloud
  Run o Workflows, y el worker consume por *pull*. La notificación es el equivalente real de
  Event Grid → Service Bus y de EventBridge → SQS. Eventarc sigue en la 9.G5. Hallazgos que
  cambian lo previsto: BDA por su API síncrona (sin bucket intermedio), `confluent-kafka` síncrono
  en un hilo (`AIOProducer` no admite cabeceras) y temas de MSK Serverless con AdminClient (sus
  APIs de temas son solo de clústeres provisionados). Queda la 4.P, que se decide antes de la
  fase 13.
- **4.P (✅ Hecha\*, 07-12-2026, PR #29):** subfases acordadas con Sergio: 4.P1 retrieval en vivo
  sobre PostgreSQL (`PgRetrieval`: léxico con `tsvector`, vector e híbrida con RRF en SQL), 4.P2
  índices gestionados (HNSW, DiskANN y ScaNN) y autenticación sin contraseña, 4.P3 su Terraform
  (Aurora serverless, Flexible Server y AlloyDB), 4.P4 Cosmos DB for NoSQL (vector, full-text e
  híbrida) con su emulador, 4.P5 su Terraform, 4.P6 comparativa con las mismas evals y 4.P7
  cierre. **Hallazgo:** AWS no tenía carril B en `services/retrieval`; `PgRetrieval` sobre Aurora
  lo cubre. **Cambio del plan** (decisión de Sergio): GraphRAG sale de la pasada y pasa a la
  [fase 16+](#fase-16--extras) (Neptune Analytics se cobra por horas y Azure no tiene equivalente
  gestionado). DocumentDB y Firestore se documentan como equivalentes de Cosmos DB, sin
  adaptador, y no se usa AlloyDB Omni en local (licencia). **Resultados (local, golden v2,
  `hashing`):** la híbrida de PostgreSQL es la mejor (MRR 0,981 frente a 0,953 en memoria) y el
  vector es idéntico en memoria, PostgreSQL y Cosmos (0,974). Hallazgos: `ts_rank_cd` no es BM25
  (falla «Los Angeles» en español), el emulador de Cosmos no tiene full-text y su DiskANN filtra
  después del `TOP` (distancia exacta en local), su imagen trae una EULA que la documentación no
  menciona y azurerm no admite la *capability* del full-text en español (`azapi`). Con la 4.P se
  cierra la pasada de paridad; lo siguiente es la fase 13.
- **Detalle**, comprobación contra el repo y lo que se queda en los despliegues:
  [conectores-candidatos.md](conectores-candidatos.md).
- **Cubre:** equivalencia de nubes (Azure → AWS → GCP) con código, no solo con chuletas.

<a id="checkpoint-p-13"></a>

## Checkpoint P→13 · Índice y plan alineados tras la pasada de paridad

**Hecho (08-12-2026, PR #30):** el índice del README nombra las pasadas por
bloque y fase (`G.0`…`G.12`, `P.2`…`P.12`, ordenadas por número de fase), renombra los checkpoints
(`12→G`, `G→P A`, `G→P B`) y da fila propia a cada fase de despliegue y a la 16+. Lo que la pasada
P aplazó a los despliegues queda en el apartado "Heredado" de las fases 13–15. **Cambio del
plan** (decisión de Sergio): la fase 14 se parte en **14 A** (recorrido de los pendientes de Azure
en una suscripción con créditos, que va **antes de la 13**) y **14 B** (el despliegue espejo en
Azure), con un presupuesto nuevo y una política de limpieza para los despliegues
([sección siguiente](#presupuesto-despliegues)). Orden de ejecución: **14 A → 13 → 14 B → 15**.
Los números no se intercambian (Azure a la 13 y AWS a la 14) porque los commits y las PR ya
fusionadas dicen "fase 13 = AWS" y "fase 14 = Azure", y no se pueden reescribir. Detalle en
[fase-13-p-checkpoint.md](fase-13-p-checkpoint.md).

<a id="presupuesto-despliegues"></a>

## Presupuesto y limpieza de recursos (fases 13–15)

Decidido el 08-12-2026 en el checkpoint P→13. Sustituye al presupuesto anterior (200 $ en Azure,
100 $ en AWS y 100 $ en GCP).

- **Es un proyecto para aprender: no hay entorno de producción** en ninguna de las tres cuentas
  personales. Nada se mantiene levantado en el tiempo: se crea cuando hace falta y se borra al
  terminar. Genaipocs y su "producción en AWS" son el contexto hipotético del diseño, no un
  entorno real.
- **14 A** (Azure, suscripción con créditos gratuitos): el límite son los créditos, y los recursos
  **pueden quedarse** entre sesiones para medir sus costes pasivos y activos.
- **13 (AWS), 14 B (Azure) y 15 (GCP)**: cuentas personales a nombre de Sergio (su correo, pago por
  uso con su tarjeta). **Máximo 10 € por fase, 30 € en total**, con presupuesto y alertas en
  Terraform (`aws_budgets_budget`, `azurerm_consumption_budget_resource_group`,
  `google_billing_budget`). Si una cuenta tiene créditos (AWS, hasta el 04-04-2027), el tope se
  mide en bruto, como ya hace el presupuesto de GCP.
- **Capa sin coste persistente** (**cambio del plan**, checkpoint S→13, 19-12-2026): en las tres
  cuentas personales puede quedarse levantado lo que cueste céntimos, con **1 € por nube y periodo
  de facturación**; lo demás sigue efímero con su tope (10 € por fase en Azure y GCP; en AWS, el
  crédito del plan Free con **31 € al mes**, recalculado con el crédito restante). Las tres fases avanzan en paralelo, una sesión por
  nube en su worktree y una sesión coordinadora. Detalle en
  [fase-13-s-checkpoint.md](fase-13-s-checkpoint.md).
  **En AWS, la capa base no se mide con etiquetas** (decidido en la 13.3, 20-12-2026): la cuenta del
  plan Free es miembro de una organización que gestiona AWS y no puede activar etiquetas de
  asignación de costes, así que se quita el presupuesto `base` y queda el mensual (total, el que lee
  el barrido). El coste de la capa base se mide en Cost Explorer por servicio, un día sin nada
  efímero encendido. En Azure y GCP sigue el presupuesto filtrado por `layer = base`.
  **Parte sin coste fusionada antes de terminar las fases** (**cambio del plan**, 20-12-2026): la
  capa base, los presupuestos y el barrido de cada nube entraron en `main` (13.1–13.3 en la PR #40,
  14 B.1–14 B.4 en la #42, 15.1–15.2 en la #41) con todo lo de pago apagado y el `plan` sin
  cambios. Lo efímero sigue en una PR nueva desde la misma rama (#52 de la 13, #50 de la 14 B y #49
  de la 15). En la 15, la #49 se cierra con la 15.3, la 15.4 y la parte local de la 15.5; activar la
  CI y la 15.6 en adelante van en otra PR nueva. El coste real de la capa base se confirma con dos o tres días de datos de facturación.
- **Política de limpieza con Terraform** para todo lo que no sea gratuito o no tenga coste 0. Se
  diseña y se prueba en la 14 A con la tabla de costes, y cada fase de despliegue la implementa
  en su primera subfase:
  - **Capa base y capa efímera.** La base solo tiene recursos de coste 0 (grupo de recursos,
    identidades, roles, presupuesto). Lo demás va detrás de un flag `*_enabled = false` por defecto
    (la convención que ya sigue el repo) y se aplica y se destruye en cada sesión.
  - **Red de seguridad** por si una sesión se queda a medias: etiqueta de caducidad en cada recurso
    con coste, un barrido programado que borra lo caducado y una acción del presupuesto al
    acercarse al tope. **Decidido en la 14 A.9:** `services/cloud_sweeper` (misma regla en las
    tres nubes; en Azure, Function App cada hora que además lee el gasto del presupuesto y por
    encima del 90 % borra toda la capa efímera). En la 13 y la 15, su adaptador (Lambda y Cloud
    Run functions) en la primera subfase. **Núcleo multinube** (checkpoint S→13, 20-12-2026):
    `SWEEPER__CLOUD=azure|aws|gcp` (Azure por defecto) y cada nube en su módulo
    `cloud_sweeper.<nube>` con `build_ports(config)`; la caducidad admite el formato de etiqueta
    de GCP (`2026-12-11t18-00z`, sin `:` ni mayúsculas).
  - **Comprobación al cerrar la sesión:** inventario desde la CLI
    ([preparar-cuentas-cloud.md](preparar-cuentas-cloud.md#5-inventario-desde-la-cli)) que confirme
    que solo queda lo de coste 0.
- **Observabilidad desde la primera subfase** (**cambio del plan**, decisión de Sergio del
  11-12-2026, tras la 14 A.7): en las fases 13, 14 B y 15, `observability_enabled = true` va con la
  primera subfase que despliega cómputo, no al final, con su tope de ingesta (Azure:
  `observability_daily_cap_gb`; AWS: retención corta de los grupos de logs; GCP: retención y
  exclusiones de logs). Motivo: en la 14 A.7 la Function App de Durable Functions no indexaba
  ninguna función y, sin Application Insights, Flex Consumption no guarda el error del worker de
  Python; con los logs activados, la causa salió en una consulta. Coste: ~0 € con el tope (Log
  Analytics y App Insights cobran por GB ingerido; lo medido, en la tabla de costes de la 14 A.9).

## Fase 14 A · Azure con créditos: recorrido de los pendientes

Añadida el 08-12-2026 en el checkpoint P→13 (decisión de Sergio). Va **antes de la 13**, aunque
su número sea mayor: es la primera parte de la fase de Azure. Ramas: `fase/14-a` y, para la 14 B,
`fase/14-b`.

**Objetivo:** recorrer los pendientes de Azure de [pendientes-cloud.md](pendientes-cloud.md)
(fases 2–12 y pasada P) en una **suscripción con créditos gratuitos**, distinta de la personal,
para medir costes, aprender lecciones y resolver dudas antes de gastar dinero propio en los
despliegues.

- **Suscripción:** con créditos gratuitos y fuera de las cuentas personales (13, 14 B y 15 van
  contra cuentas a nombre de Sergio). Al iniciar la fase se concretan el importe y la caducidad
  de los créditos, el tenant y un perfil aislado de `az` propio (`AZURE_CONFIG_DIR`).
- **Recursos que pueden quedarse:** a diferencia de las otras fases, aquí se mantienen creados
  entre sesiones para medir dos costes por recurso: **pasivo** (solo por existir: AI Search
  Basic, Flexible Server...) y **activo** (por uso: tokens, páginas, RU, ejecuciones). Siempre
  dentro de los créditos y con alertas.
- **Entregables:** las casillas de Azure cerradas, con su resultado en el doc de cada fase; una
  **tabla de costes de Azure** (pasivo por día y activo por operación de cada recurso) que decide
  qué es coste 0 y qué se crea y se borra en las fases 13, 14 B y 15; la política de limpieza diseñada y
  probada en Azure; y las lecciones en [lecciones-aprendidas.md](lecciones-aprendidas.md).
- **Riesgo que hay que resolver al iniciar:** el estado de Terraform de Azure es local y único. Con
  dos suscripciones (14 A y 14 B) hay que separarlo (un `terraform workspace` o un estado por
  suscripción), para que el `plan` de una no proponga borrar lo de la otra. **Resuelto en la
  14 A.1:** workspace `creditos` con su `creditos.tfvars` y una precondición que para el `plan` si
  el fichero de variables no es del workspace seleccionado.
- **Cubre:** FinOps con números reales (coste pasivo frente a activo), validación en la nube y
  equivalencias con lo medido.
- **Subfases** (al iniciar, 08-12-2026; detalle y resultados en
  [fase-14-a-azure-creditos.md](fase-14-a-azure-creditos.md)):
  1. **14 A.1** Suscripción y capa base de coste 0 (perfil de `az`, estado separado, presupuesto).
  2. **14 A.2** **Migración de modelos** (cambio del plan, decisión de Sergio): los `gpt-4.1` son
     Deprecated y una suscripción nueva no puede desplegarlos (se retiran el 14-04-2027). Los
     modelos de destino se eligen con la cuota de la suscripción, el precio y una eval corta.
  3. **14 A.3** Indexación y retrieval (AI Search, carriles A y B, Foundry IQ, 3.P).
  4. **14 A.4** **Costes en euros** (cambio del plan, decisión de Sergio del 08-12-2026): todo
     coste calculado o mostrado (evals, topes `--budget-eur`, informes, demos, telemetría,
     Prometheus y Grafana) en euros, con un tipo de cambio único en la configuración. Los precios por
     millón siguen en dólares (dato de la fuente). Hecha: `COSTS__*`, `--budget-eur`,
     `genaipocs_llm_cost_EUR_total`, `llm_daily_budget_eur`; excepciones en el doc de la fase.
  5. **14 A.5** Bases de datos (4.P: Flexible Server con DiskANN y Cosmos DB).
  6. **14 A.6** Agentes y guardrails (7.P, 8.P, suites con LLM y juez).
  7. **14 A.7** Multi-agente y escala (9.P, Service Bus asíncrono, caché semántica, streaming).
  8. **14 A.8** Observabilidad y LLMOps (App Insights, Foundry Tracing, 12.P2–12.P4).
  9. **14 A.9** Tabla de costes y política de limpieza probada. Todo lo destructivo de la 14 A
     (apagar, borrar, `destroy`) se deja para aquí (decisión de Sergio del 08-12-2026). Hecha:
     barrido `services/cloud_sweeper` (Python con puertos, decisión de Sergio del 11-12-2026) con
     etiquetas `layer`/`expires_on` y el gasto del presupuesto. El borrado de lo de pago, cuando
     Sergio lo diga con la PR de la 14 A fusionada (respaldo: el barrido del 31-12-2026).
  10. **14 A.10** (**cambio del plan**, decisión de Sergio del 11-12-2026): **levantar de nuevo**
     lo borrado y medirlo. Un script por nube que recrea la capa efímera y recarga sus datos
     (índice de AI Search, migraciones y chunks de PostgreSQL, colas), con el tiempo de cada paso
     (RTO), sus riesgos (nombres globales, borrado suave, roles que tardan en propagarse) y su
     coste. Base para saltar de nube: el diseño de la **conmutación entre nubes** (caída,
     saturación, coste) se hace aquí y la prueba real, con las tres desplegadas (fase 16+).
  11. **14 A.11** (**cambio del plan**, decisión de Sergio del 12-12-2026): **configuración y
     secretos** en la nube, planificados, probados e implementados en la 14 A y no en la 14 B. App
     Configuration (un almacén por entorno; Terraform publica los valores de la infraestructura y
     las apps leen con su identidad) y Key Vault solo para lo que no puede ser Entra ID, como
     referencias desde App Configuration. Equivalentes: AppConfig + Parameter Store + Secrets
     Manager (AWS) y Parameter Manager + Secret Manager (GCP). De paso, una sola observabilidad por
     entorno (Azure ML sobre el App Insights principal). Hechos 11.1 y 11.2 (12-12-2026):
     `app_config.tf` (Free + Key Vault RBAC, 41 claves publicadas por Terraform) y una fuente de
     Pydantic Settings con `APP_CONFIG__ENDPOINT` (puerto `ConfigurationSource`). Hecho 11.3: el
     barrido lee una referencia de plataforma y un *feature flag* (`sweeper-apply`) que apaga el
     borrado sin redesplegar. Hecho 11.4: `azureml_shared_observability` (por defecto, Azure ML
     sobre el App Insights principal); la 14 A conserva el suyo, porque cambiarlo reemplaza el
     workspace y su historial de MLflow (decisión de Sergio del 12-12-2026).

  **Cerrada el 13-12-2026** (✅ Hecha*): además, el juez de agentes calibrado pasa a gate (kappa
  0,73 en un conjunto nuevo) y los A/B con modelo real deciden (prompt v1 y `terra`); 24,02 € de
  Cost Management del 01 al 12-12. **Cierre de lo pendiente** (13 al 17-12-2026, PR #32): lo de
  pago borrado (con el barrido, levantado de nuevo con un RTO de 14 min 17 s y borrado con
  Terraform), alertas de log cada 15 min y coste pasivo medido de 0,073 €/día; 26,83 € del 01 al
  16-12 ([resultados](fase-14-a-azure-creditos.md#14-a10-medido-el-13-12-2026)).

  **La 14 A es el laboratorio** (decisión de Sergio del 12-12-2026): todo es DEV (13, 14 A, 14 B y
  15), pero se diseña como si pudiera haber más entornos (DEV, QAS, PRE, PRO). En la 14 A se puede
  ir y volver, gastar de más o repetir, para que 13, 14 B y 15 salgan a la primera.

  Se quedan en la 14 B (necesitan servidores en HTTPS o imágenes publicadas): APIM y sus
  políticas y OAuth (6.P2, 6.P3), App Registrations con OBO, A2A con Entra ID, KEDA en Container
  Apps y Azure Load Testing.

<a id="fase-s"></a>

## Fase S · Seguridad y cumplimiento de la IA agéntica

Añadida el 13-12-2026 (decisión de Sergio). Es un **checkpoint de seguridad**, una pasada como la G y
la P (subfases `S.1`, `S.2`...), y va **antes de la 13**. Sale de la idea aparcada «Repaso final»
(OWASP LLM Top 10 y EU AI Act) y absorbe la del atacante adaptativo con PyRIT (de la 12.G3). Rama
`fase/s`; doc [fase-s-seguridad.md](fase-s-seguridad.md).

**Objetivo:** demostrar con tests e informes qué amenazas de la IA agéntica cubre el repo, traducirlo
al idioma de un regulador y medirlo con un atacante adaptativo. Cada resultado, con su número, su
fecha y su fuente, como en la 14 A (para los posts).

- **Subfases** (al iniciar, 13-12-2026):
  1. **S.1** Modelo de amenazas (coste 0): amenaza (OWASP Top 10 for LLM Applications **2026**, con
     el ID de 2025 al lado, y OWASP Top 10 for Agentic Applications 2026) → control → test o
     informe → hueco. Un check en la CI falla si una fila apunta a un test o un fichero que no
     existe (`scripts/check_threat_model.py`). **Cambio del plan** (decisión de Sergio): la lista de
     LLM es la de 2026, que renumera la de 2025; se vuelve a verificar en la S.6.
  2. **S.2** «Si Genaipocs fuera una entidad financiera» (coste 0): AI Act (Reglamento 2024/1689
     con el Omnibus 2026/1744; los agentes del repo, transparencia del art. 50; qué cambiaría con un
     caso del anexo III, como el scoring de crédito, de alto riesgo desde el 02-12-2027), RGPD
     (evaluación de impacto ligera) y DORA (proveedores TIC, concentración, salida, registro,
     incidentes y pruebas de resiliencia). Un mapa a lo que existe, no asesoría legal.
  3. **S.3** Identidad del agente de punta a punta: quién firma qué token, con qué algoritmo, para
     qué audiencia y cuánto dura (Entra OBO, token exchange de AgentCore, `signJwt` de GCP, Agent
     Identity 3LO) e inventario de lo que aún usa clave. El **OBO real con Entra** se aplaza a la
     14 B (decisión de Sergio), con la puerta abierta: si antes de cerrar la S la sesión de la 14 A
     ha terminado y la nube está estable, se adelanta aquí.
  4. **S.4** Inventario criptográfico tipo CBOM (coste 0): firma de JWT, TLS, claves de KMS, Key
     Vault y Cloud KMS, y hashes del dominio; qué es vulnerable a un ordenador cuántico, qué depende
     del proveedor y qué ofrece cada nube en postcuántico (ML-KEM, ML-DSA). No se implementa PQC.
  5. **S.5** Atacante adaptativo de varios turnos con PyRIT (`RedTeamingAttack`, `CrescendoAttack`)
     sobre `LLMPort`, con `CostMeter` y `--budget-eur`, contra el agente con harness y con un
     detector determinista de brechas. **Cambio del plan** (decisión de Sergio): se prueba además
     el AI Red Teaming Agent de Foundry (preview) en un entorno aparte, para documentarlo aunque no
     sea comparable uno a uno.
  6. **S.6** (**cambio del plan**, decisión de Sergio): cerrar los huecos baratos de S.1, S.2 y
     S.4 (análisis de dependencias y escaneo de secretos en la CI, Dependabot para `uv` y Docker,
     imágenes base fijadas por digest, md5 marcado como no criptográfico, TLS 1.3 como mínimo donde
     se pueda, test de que ninguna tool ejecuta código; de la S.5, que `home_city` no admita una
     orden hecha solo de letras; de la S.2, el aviso de
     IA del art. 50.1 y el marcado del contenido generado del 50.2, y decidir los valores por
     defecto con residencia en la UE: `DataZoneStandard` en Azure y `eu` en Gemini), volver a
     verificar la lista de OWASP (2026 o posterior) y el estado de la sesión de la 14 A en Azure.
- **Al cerrar** (18-12-2026, `✅ Hecha*`): todo lo previsto, más tres cambios decididos en la S.6:
  tope de euros por conversación (LLM06), interruptor de parada por agente (ASI10) y secret
  scanning con push protection de GitHub. El **OBO real** se iba a adelantar, pero la suscripción
  de la 14 A no está en el tenant personal: queda preparado (`infra/terraform/azure-identity`,
  `MCP__EXCHANGER=entra`, mapeo de `oid` a cliente) y la prueba de extremo a extremo va a la 14 B.
  Resultados en el [doc](fase-s-seguridad.md#2-resultados); pendientes en
  [pendientes-cloud.md](pendientes-cloud.md#fase-s).

<a id="fase-13--despliegue-en-aws-producción-principal"></a>

## Fase 13 · Despliegue en AWS (nube principal de Genaipocs)

**Objetivo:** llevar todo a la nube de Genaipocs con IaC y CI/CD, en un entorno efímero y con un
máximo de 10 € ([presupuesto](#presupuesto-despliegues)). Va después de la 14 A.

- **Aprenderás:**
  - Terraform en AWS (los módulos ya existen con lo caro en `*_enabled = false`).
  - **Cómputo:** ECS Fargate primero y **EKS** después (efímero: `apply` → probar → `destroy`), para
    comparar; **Lambda** para los *triggers* de indexación.
  - **Modelos:** Bedrock.
  - **Datos y mensajería:** SQS y SNS / EventBridge, Aurora PostgreSQL, S3 Vectors.
  - **Seguridad y red:** Secrets Manager, IAM Roles (el equivalente a Managed Identity), VPC y
    *private endpoints*, API Gateway + WAF.
  - **CI/CD:** GitHub Actions con **OIDC** (sin claves), despliegue *blue/green* o *canary*, con
    `release-gate` como condición. **Sin entorno de producción** (checkpoint P→13): un único
    entorno efímero; las etapas dev → pro se modelan en el pipeline (entornos de GitHub con
    aprobación) sobre ese mismo entorno.
  - **Política de limpieza de AWS** en la primera subfase, con lo diseñado en la 14 A.
  - **Ecosistema nativo de AWS (compromiso del plan):** un ejemplo pequeño con **CDK** y otro con
    **CodeBuild `buildspec.yml`**, para comparar con Bicep y Azure Pipelines.
- **Entregables:** infraestructura reproducible y pipeline de despliegue con gates de evals.
- **Cubre:** CI/CD, equivalencia de nubes (AWS) y producción.
- **Primera decisión de la fase: decidida en la 13.1 (19-12-2026)**: `eu-north-1`, sin funciones
  avanzadas ni Organizations; el repo pasa de `eu-west-1` a `eu-north-1`; allí no hay rerank de
  Bedrock ni Bedrock Data Automation ([checkpoint S→13](fase-13-s-checkpoint.md)). Contexto
  (checkpoint G→13 B, 27-11-2026): la cuenta de AWS de Sergio es
  de la **nueva experiencia** (proyecto en `eu-north-1`, sin root ni Identity Center, plan Free con
  crédito hasta el 04-04-2027). Antes de proponer subfases, comprobar en `eu-north-1` Claude Haiku
  4.5, Knowledge Bases, S3 Vectors y AgentCore, y si el proveedor de Terraform acepta las
  credenciales de `aws login`; con eso, decidir con Sergio entre quedarse en el proyecto (crédito y
  límite de gasto, una región; el repo pasaría de `eu-west-1` a `eu-north-1`) o activar las funciones
  avanzadas (todo AWS, Organizations e Identity Center; irreversible). Detalle en
  [preparar-cuentas-cloud.md](preparar-cuentas-cloud.md#11-aws-dos-tipos-de-cuenta).
  Dos datos más de la verificación de la 2.P (28-11-2026): el router gestionado de Bedrock (Nova)
  **no está en `eu-north-1`** (sí en `eu-west-1`, `eu-central-1` y `eu-west-3` con perfil `eu.`), y
  Anthropic ya marca Claude Haiku 4.5 como *legacy* (sucesor: Haiku 5.5; en Bedrock no tiene fecha
  de fin antes de mayo de 2027): decidir aquí si el modelo `strong` de AWS pasa a Haiku 5.5.
- **Heredado de fases anteriores** (detalle en [pendientes-cloud.md](pendientes-cloud.md)):
  - Imagen ARM64 del Runtime de AgentCore en ECR (fase 7).
  - Colas del flujo asíncrono con DLQ en SQS y workers con `ORCHESTRATOR__BROKER=sqs` (fase 9).
  - ECS + *target tracking* por mensajes en cola (fase 10).
  - X-Ray Transaction Search, `observability_enabled` y collector ADOT (fase 11).
  - Servidores MCP en HTTPS y `mcp_gateway_enabled` (fase 6). `grant_type = "TOKEN_EXCHANGE"` de
    `infra/terraform/aws/mcp_gateway.tf` ya lo acepta la API en el AWS Emulator (G→13.3, que valida
    contra los modelos de API de AWS); falta verlo en AWS con los targets reales.
  - Probar antes en el AWS Emulator: `terraform test -test-directory=tests-emulator` (G→13.3)
    aplica el módulo entero salvo `queue_workers` (`PutScalingPolicy` con *metric math* da 501).
  - A2A con Cognito *client credentials* (fase 9).
  - `edge_api` detrás de un balanceador: fijar `--forwarded-allow-ips` de uvicorn (por defecto confía
    en `X-Forwarded-For` desde 127.0.0.1; ver `services/edge_api/src/edge_api/identity.py`).
  - Workflow de CI para los jueces LLM (manual o programado, con OIDC y `--budget-eur`).
  - Carril A de evals en AWS (**Bedrock Evaluations**): asignado a la 13 en el checkpoint G→13,
    **se adelanta a la 5.P** de la [pasada de paridad](#pasada-p) (checkpoint G→13 B; hecha el
    28-11-2026). Aquí solo se ejecuta en la nube
    ([pendientes](pendientes-cloud.md#fase-5-paridad)), y se puede sumar la evaluación de la
    Knowledge Base invocada por el servicio (`knowledgeBaseConfig`), que la 5.P dejó fuera.
  - Los servicios de AWS que son configuración del despliegue (*usage plans*, AgentCore
    Observability, KEDA en EKS, CDK, SAM local): [conectores-candidatos.md](conectores-candidatos.md#23-se-quedan-en-las-fases-de-despliegue).
- **Heredado de la pasada P** (checkpoint P→13; cada punto con su casilla en
  [pendientes-cloud.md](pendientes-cloud.md#validacion-pasada-p)):
  - **Código** que la pasada dejó para el despliegue: que `create_runtime_app` (AgentCore) envuelva
    el agente en `TracedAgent` y llame a `setup_observability`, con `TELEMETRY__SERVICE_NAME` =
    `<runtime>.DEFAULT` (sin eso, el canal de evaluación de la 12.P6 no emite); igualar a
    `POSTGRES__AUTH=aws` lo que aún usa contraseña (scripts de carga con asyncpg, el psycopg de
    LlamaIndex y los checkpoints de LangGraph, 4.P2); y un modo de `rag_evals/databases.py` contra
    el índice ya cargado para repetir en la nube la comparativa de la 4.P6.
  - Aurora serverless con autenticación IAM como **carril B de retrieval en AWS** (`PgRetrieval`,
    4.P), en red privada (hasta aquí, pública solo para una IP).
  - MSK Serverless, efímero y desde la VPC (3.P6).
  - AgentCore Policy en `LOG_ONLY` y después `ENFORCE`, con los servidores MCP en HTTPS y
    `mcp_gateway_enabled` (6.P2). OAuth saliente: `partner_return_url` en la workload identity del
    gateway y el agente que muestra la URL de consentimiento, con login de Genaipocs en la página
    de vinculación para cerrar el riesgo de *phishing* de la URL (6.P3; también en la 14).
  - Permisos del despliegue: política de invocación del AgentCore harness para el rol del backend
    (7.P4), Comprehend en el runtime y los workers (`comprehend_pii_enabled`, 8.P3; en producción,
    `GUARDRAILS__PII=aws`) y política `case-reviewer` para la consola de operaciones (9.P1).
  - AgentCore Evaluations con el agente desplegado y el canal de evaluación (12.P5–12.P6).

<a id="fase-14--despliegue-espejo-en-azure"></a>

## Fase 14 B · Despliegue espejo en Azure

**Objetivo:** el mismo sistema en el terreno de Sergio, para dominar la traducción en ambos sentidos.
En la suscripción personal, efímero y con un máximo de 10 € ([presupuesto](#presupuesto-despliegues)),
partiendo de lo medido en la 14 A (tabla de costes, lecciones y política de limpieza de Azure). En
los docs anteriores al checkpoint P→13, "fase 14" es esta 14 B.

- **Aprenderás:**
  - **Cómputo:** Container Apps frente a **AKS** (efímero), Functions.
  - **Modelos y agentes:** Foundry.
  - **Datos y mensajería:** Service Bus / Event Grid, PostgreSQL Flexible Server, AI Search.
  - **Seguridad y red:** Key Vault + Managed Identity, APIM + Front Door / WAF.
  - **IaC:** Terraform (estado en **backend remoto**: hasta aquí es local y no se borra), y Bicep
    opcional para comparar.
- **Entregables:** despliegue espejo y **chuleta de equivalencias** construida con lo desplegado.
- **Cubre:** equivalencia de nubes en ambos sentidos.
- **Heredado:** App Registrations como código con `azuread` y OBO de extremo a extremo (fase 6,
  decisión del 18-10-2026: nada a mano en el tenant), `apim_enabled`, colas en Service Bus con
  `ORCHESTRATOR__BROKER=servicebus` (fase 9), Container Apps + KEDA `azure-servicebus` (fase 10),
  tokens de servicio de Entra ID para A2A (fase 9), `--forwarded-allow-ips` como en la 13. Del
  checkpoint G→13: la subida incremental de blobs del carril A (`upload_if_changed`) ya está
  probada contra Azurite, pero no la identidad gestionada ni RBAC; y `azurerm` no puede apuntar a
  ningún emulador, así que el primer `plan` de Azure es el real. Del checkpoint G→13 B: los
  servicios de Azure que son configuración del despliegue (APIM como AI gateway, Front Door + WAF,
  Foundry Tracing, KEDA en AKS, Bicep, Functions Core Tools, Microsoft MCP Gateway):
  [conectores-candidatos.md](conectores-candidatos.md#23-se-quedan-en-las-fases-de-despliegue).
- **Heredado de la pasada P** (checkpoint P→13): Flexible Server con Entra ID y DiskANN como carril
  B de retrieval y Cosmos DB en red privada (hasta aquí, públicos solo para una IP; 4.P); OAuth
  saliente con el credential manager de APIM y la página de vinculación con login (6.P3); los hilos
  de los sabores de código en PostgreSQL o Cosmos DB junto a la memoria de Foundry (7.P); Azure
  Language en F0 (corta con `429` al agotarse; el tier S, solo si la 14 A demuestra que hace falta,
  8.P); Entra ID delante de `decide` de
  Durable Functions y la interfaz web de operaciones (9.P); y la evaluación continua de Foundry con
  el agente publicado (12.P5).

## Fase 15 · Despliegue espejo en GCP

**Objetivo:** cerrar el triángulo con la tercera nube, con las mismas evals. En la cuenta personal,
efímero y con un máximo de 10 € ([presupuesto](#presupuesto-despliegues)).

- **Aprenderás:** Cloud Run / GKE (efímero), Agent Runtime, Pub/Sub, Cloud SQL / AlloyDB con
  autenticación IAM, Agent Retrieval (antes Vector Search; efímero), Memorystore, Cloud Armor,
  Workload Identity Federation en la CI (ya en `infra/terraform/gcp/identity.tf`).
- **Entregables:** despliegue espejo y columna GCP de la chuleta validada con lo desplegado.
- **Cambio del plan** (19-12-2026, al iniciar la fase con el alcance del checkpoint S→13): capa sin
  coste persistente (1 € por mes natural) y capa efímera (10 € por fase), con un presupuesto de la
  fase de 11 € y periodo propio que vigila el barrido. Estado de Terraform en **Cloud Storage** desde
  la 15.1; **Firestore** con búsqueda vectorial como base sin coste de los embeddings de Gemini
  (15.3); imágenes en **GHCR público**, que Cloud Run lee sin registro propio; y el barrido borra
  toda la capa efímera al 90 % del presupuesto de la fase (se descarta desvincular la facturación).
  Subfases en [fase-15-gcp.md](fase-15-gcp.md).
- **Heredado:** los pendientes de GCP de cada subfase `N.G` en
  [pendientes-cloud.md](pendientes-cloud.md). Del checkpoint G→13: Cloud Storage no tiene emulador
  oficial y ningún emulador de GCP sirve para aplicar el Terraform, así que su subida y la IaC solo
  se validan en la nube. Del checkpoint G→13 B: AlloyDB, KEDA en GKE e Infrastructure Manager
  ([conectores-candidatos.md](conectores-candidatos.md#23-se-quedan-en-las-fases-de-despliegue)).
  De la pasada P (checkpoint P→13): AlloyDB con autenticación IAM y ScaNN como base de datos del
  despliegue (su Terraform existe desde la 4.P3); Managed Kafka, efímero y desde la VPC (3.P6);
  OAuth saliente con Agent Identity y `agent_gateway_enabled` (6.P3); y que `create_runtime_app`
  (Agent Runtime) envuelva el agente en `TracedAgent` para que los Online Monitors lean el canal de
  evaluación (12.P5–12.P6).

## Fase 16+ · Extras

- **MLOps:** *fine-tuning* de embeddings o de un reranker con datos de Genaipocs (SageMaker / Azure ML /
  Agent Platform) y medición con las evals de la fase 5.
- **Recomendador de eventos** (ML clásico + LLM).
- Multi-región y residencia de datos (UE / EE. UU.).
- **Conmutación entre nubes** (decisión de Sergio del 11-12-2026, diseño en la 14 A.10): pasar
  Genaipocs de una nube a otra ante una caída, saturación (cuotas, `429`) o coste, con el RTO
  medido al levantar cada nube y la recarga de datos. Requiere las tres desplegadas (13, 14 B, 15).
- **FinOps:** coste por conversación y presupuestos.
- Modelos *self-hosted* (vLLM en EKS/AKS/GKE con GPU) frente a la API gestionada.
- **Text-to-SQL analítico** sobre un *data warehouse* (Redshift / Athena frente a Fabric / Synapse
  frente a BigQuery). La fase 8 cubre solo el text-to-SQL operativo.
- **Mismo modelo por otra nube** (sacado de la 2.P el 28-11-2026): fallback "mismo modelo, otra
  nube" con Claude en las tres (Bedrock, Foundry y Agent Platform) en vez de "otro modelo". Se
  retoma después de medir el comportamiento entre proveedores. Detalle y verificación en
  [conectores-candidatos.md](conectores-candidatos.md#mismo-modelo).
- **Modelos de decisión** (*System One*, investigados el 28-11-2026): Microsoft-Decision,
  Gemini Decision, Jev o Strands Decider detrás de un `DecisionPort`, para routing, triaje, juez de
  primer filtro y guardrails. Aún sin paridad entre nubes ni madurez. Detalle y dónde encaja:
  [conectores-candidatos.md](conectores-candidatos.md#modelos-de-decision).
- **GraphRAG** (sacado de la 4.P el 07-12-2026): RAG sobre grafo para preguntas de relación
  ("¿qué eventos del mismo partner...?") con Bedrock KB + Neptune Analytics y Spanner Graph; en
  Azure, sin servicio gestionado (GraphRAG de código abierto o Apache AGE en PostgreSQL). Se saca
  porque es una fase entera, tiene coste por horas y no hay paridad.

## Ideas aparcadas (sin fase asignada)

- **13 B, AWS con la cuenta en el plan Paid** (aparcada en la 13.4, 26-12-2026): el plan Free excluye
  las ofertas de Marketplace y todos los Claude de Bedrock dan 403 (`agreementAvailability`
  `NOT_AVAILABLE`), así que la 13 sigue sin Claude (Nova 2 Lite y un juez de otra familia). La 13 B
  pasaría la cuenta a Paid para tener Claude 5.5 (Haiku de *strong* y Sonnet de juez). El crédito
  que quede se aplica a las facturas, pero se pierde el tope duro del plan Free: el gasto ya no se
  para solo al agotar el crédito. El soporte de Claude 5 en `bedrock.py` y LiteLLM ya está hecho.
- **Tool de compra** con `Idempotency-Key` y aprobación humana: propuesta en la 6, aplazada a la 8 y
  luego a la 9, que no la hizo. Es trabajo local, no de nube.
- **Golden dataset más difícil** (fase 5): Hit@5 está saturado; faltan preguntas sintetizadas con LLM
  y paráfrasis.
- **Job de CI con el extra `evals`** (RAGAS y DeepEval): hoy la CI nunca los ejecuta, así que una
  subida de esas librerías puede romper los adaptadores sin que nadie lo vea.
- **Clasificador de seguridad** basado en un modelo razonador sin capa de respuesta (Sergio lo
  mencionó al principio; sin referencia concreta). Encajaría en el routing (fase 2) o como guardrail
  (fase 8). Alternativas conocidas: modelos de política como Llama Guard o gpt-oss-safeguard, y
  los [modelos de decisión](conectores-candidatos.md#modelos-de-decision) (28-11-2026).
- **Repaso final** (del checkpoint 12→13): casos contados con el método STAR, fine-tuning frente a
  RAG, multimodal, FinOps y un ejercicio práctico de presentación de la arquitectura. OWASP LLM Top
  10 y EU AI Act pasan a la [fase S](#fase-s) (13-12-2026).
- **Pasar a Python 3.13 o superior** (de la PR #35 de Dependabot, 19-12-2026): hoy el repo fija 3.12
  (`.python-version`, `uv.lock` y las imágenes). Subir exige rehacer el lock, comprobar que todas
  las dependencias (frameworks de agentes, PyRIT, Presidio, ragas) publican ruedas para la versión
  nueva y pasar la CI y los gates de evals; Dependabot ya no lo propone por su cuenta.
- **Fatiga del aprobador** (de la S.1, ASI09): medir aprobaciones por revisor y hora en la espera
  humana y avisar cuando una persona aprueba demasiado rápido o demasiado seguido.
- **Sabor `managedagents`** (de la 7.G5): la Managed Agents API (Antigravity) como décimo sabor,
  con el bucle `requires_action` → `function_result` como `foundry`, si la prueba de *custom
  functions* en Agent Platform sale bien ([pendientes](pendientes-cloud.md#fase-7-gcp)) y deja de
  ser Pre-GA.
- **Atacante adaptativo con PyRIT en las tres nubes** (de la 12.G3, decidido con Sergio; pasa a la
  [S.5](#fase-s) el 13-12-2026): ataques
  multiturno (`RedTeamingAttack`, `CrescendoAttack`) con el atacante como un `PromptTarget` propio
  sobre `LLMPort` (cualquier nube, con `CostMeter`). El objetivo sería el agente con harness y el
  puntuador, uno determinista sobre las brechas del mundo, sin juez LLM. PyRIT 1.1 reescribió su
  API (objetivos, puntuadores y memoria), y ni Azure ni AWS lo tenían: es trabajo nuevo, no
  paridad. Hasta entonces, promptfoo con atacante LLM (`redteam-llm-<nube>.yaml`) cubre la
  generación de ataques.
- Fijar la versión de `uv` en la CI (`version:` de `setup-uv` o `required-version`), igual que los
  Dockerfiles fijan `uv:0.12.17`.
