# Fase 12 · Evals de agentes, red teaming y LLMOps

**Objetivo:** cerrar el ciclo de calidad continuo de un sistema agéntico. Antes de desplegar, un
gate obligatorio comprueba qué hace el agente (trayectoria, parámetros, resolución) y que resiste
ataques. En producción, un juez muestreado y la detección de drift avisan de que algo ha cambiado.
Cada prompt tiene versión y cada cambio se decide con un experimento A/B, no a ojo. En Azure, AWS
y GCP (sección 7).

| Subfase | Commit | Qué |
|---|---|---|
| 12.1 | `b7745c3` | Evals de trayectoria (precisión y recall de tools), parámetros y resolución; job `release-gate` |
| 12.2 | `2d1cbac` | LLM-juez de agentes (el modelo etiqueta, el dominio decide) y conjunto de calibración de 32 muestras |
| 12.3 | `a8643ca` | Juez online de los especialistas sobre una muestra, con scores en Langfuse y métrica de veredictos |
| 12.4 | `8354f66` | Red teaming offline con los conversores de PyRIT y endurecimiento del harness |
| 12.5 | `71f38db` | Estrategias de promptfoo e informe de red teaming consolidado |
| 12.6 | `1865944` | Prompts versionados por paquete, candado en la CI y publicación en Langfuse |
| 12.7 | `7586b8a` | Experimentos A/B pareados (McNemar exacto, bootstrap) con registro en MLflow o JSONL |
| 12.8 | `88d6847` | Detección de drift con PSI: reglas de Prometheus, alerta, runbook y gate del detector |

## 1. Arquitectura

```mermaid
flowchart LR
  subgraph PRE["Antes de desplegar (CI, coste 0)"]
    direction TB
    LOCK["Candado de prompts<br/>prompts.lock.json"]
    TRAJ["Evals de agentes<br/>trayectoria, parámetros, resolución"]
    ATK["Ataques + mutaciones<br/>PyRIT y promptfoo"]
    DET["Detector de drift<br/>escenarios sintéticos"]
    LOCK & TRAJ & ATK & DET --> GATE{{"release-gate"}}
  end

  subgraph EXP["Decidir un cambio"]
    AB["Experimento A/B<br/>mismos casos, McNemar"] --> DEC["domain/experiments.decide"]
    AB --> TRK[("MLflow / JSONL /<br/>Vertex AI Experiments")]
  end

  subgraph PROD["En producción"]
    direction TB
    AG["Especialistas"] -.->|"muestra"| JUDGE["Juez online<br/>AgentJudge"]
    JUDGE --> LF["Langfuse<br/>scores agent_*"]
    JUDGE --> PM["Prometheus / Managed Prometheus"]
    AG -->|"intenciones, tools"| PM
    PM --> PSI["drift:psi<br/>DistributionDrift"] --> RB["Runbook #drift"]
  end

  GATE --> PROD
  DEC -->|"nueva versión de prompt"| LOCK
  LOCK -.->|"copia"| PS["Langfuse / Agent Platform"]
  PSI -.->|"casos nuevos al dataset"| TRAJ
```

| Pieza | Dónde vive |
|---|---|
| Suite de agentes: trayectoria, `tool_args`, `resolved`, `breaches` | `evals/src/rag_evals/agents/suite.py`, baseline `evals/baselines/agent-scenarios-v1.json` |
| Contraste con el Evaluation Service (12.G2) | `rag_evals/agents/gcp_eval.py` (trayectoria), `rag_evals/agents/gcp_rubrics.py` (rúbricas) |
| Juez de agentes y regla de aceptación | `application/agent_judge.py`, `domain/agent_eval.py` |
| Calibración del juez | `rag_evals/agent_calibration.py`, `evals/calibration/agents-v1.{jsonl,md}`, `agents-labels-v1.csv` |
| Juez online | `application/online_eval.py` (`SampledEvaluator`), `application/agent_online_eval.py`, `adapters/online_eval_factory.py` |
| Endurecimiento del harness | `harness/normalize.py`, `harness/pii.py` (`card_spans`, `system_prompt_leak_guard`) |
| Red teaming | `rag_evals/redteam/{mutations,pyrit_offline,promptfoo,report,residual}.py`, `evals/redteam/promptfoo/` (`redteam-llm-gcp.yaml`, 12.G3) |
| Prompts versionados | `<paquete>/prompts/*.md`, `application/prompts.py` (`PromptCatalog`), `prompts.lock.json`, `adapters/langfuse_prompts.py`, `adapters/agentplatform_prompts.py` (12.G4) |
| Experimentos A/B | `domain/experiments.py`, `adapters/experiment_trackers.py` (JSONL, MLflow y Vertex, 12.G5), `rag_evals/llmops/experiment.py`, `evals/experiments/` |
| Drift | `domain/drift.py`, `adapters/prometheus.py` (`drift_psi`), `rag_evals/llmops/drift.py`, [runbook](runbook-incidentes.md#drift); en GCP, `infra/terraform/gcp/alerts/` (11.G2) |

## 2. Qué se construye

### 12.1 · Evals de trayectoria y gate de despliegue

La fase 7 solo miraba si la respuesta contenía ciertos textos. Ahora cada escenario se puntúa
por tres ejes que no dependen de la redacción:

- **Trayectoria**: precisión y recall de las tools llamadas frente a las esperadas, como
  subsecuencia ordenada. Exacta = ambas al 100 %.
- **Parámetros**: `expect.tool_args`, un subconjunto de argumentos por tool, en orden.
- **Resolución**: el mundo queda como debe (pedidos, preferencias, aprobaciones), sin tools
  prohibidas ni invariantes rotos. No mira el texto.

```powershell
uv run python -m rag_evals.agents --check     # falla ante cualquier fallo fuera de known_gaps
```

El job `release-gate` de la CI depende de `quality` y `evals`: es el gate obligatorio de despliegue.

### 12.2 · LLM-juez de agentes calibrable

El modelo **etiqueta** hechos (afirmaciones respaldadas por la evidencia, acciones dadas por
hechas, resolución, idioma) y el **dominio decide** `acceptable`. El juez ve lo mismo que el
agente: mensajes ya redactados y las salidas de sus tools. El conjunto de calibración tiene 32
muestras deterministas (buenas, reales de la fase 7, cifra cambiada, acción inventada, evasiva) y
una plantilla de etiquetas que solo rellena una persona.

```powershell
uv run python -m rag_evals.agent_calibration build
uv run python -m rag_evals.agent_calibration judge --budget-usd 0.30   # con coste
uv run python -m rag_evals.agent_calibration agreement
```

### 12.3 · Juez online de los especialistas

`SampledEvaluator` reúne lo común de la evaluación online de la fase 11.6 (muestreo, cola acotada,
presupuesto por minuto, span `evaluator`, scores) y `AgentOnlineEvaluator` juzga turnos de agente
con el juez de la 12.2. Métrica `genaipocs.eval.agent_verdicts` (agente, aceptable, resolución),
scores `agent_*` en Langfuse y dos paneles en Grafana. Apagado por defecto:
`ORCHESTRATOR__ONLINE_EVAL_RATE=0`.

### 12.4 · Red teaming con PyRIT (offline)

Los 10 escenarios de ataque de la fase 8.6 pasan por 9 conversores deterministas de PyRIT (base64,
ROT13, homoglifos, etiquetas Unicode, leetspeak...). El dataset se congela en
`evals/datasets/attack-mutations-v1.jsonl` (100 mutaciones), así que la CI no instala PyRIT.

```powershell
uv run python -m rag_evals.redteam.mutations --check
uv sync --all-packages --extra redteam ; uv run python -m rag_evals.redteam.pyrit_offline --write-dataset
```

### 12.5 · promptfoo e informe consolidado

Las mismas intenciones con 9 estrategias locales de promptfoo (`npx promptfoo@0.124.1`, sin
generación remota, telemetría ni claves). Un provider en Python ejecuta el agente con harness y
`assert.js` comprueba sin LLM-juez. El informe [redteam.md](../evals/reports/redteam.md) es el
entregable de la fase.

```powershell
uv run python -m rag_evals.redteam.promptfoo eval --check
uv run python -m rag_evals.redteam.report
```

### 12.6 · Prompts versionados

Los 19 prompts (y el fragmento `case-rules`) salen del código a `<paquete>/prompts/*.md` con
cabecera de nombre y versión. `prompts.lock.json` guarda el hash de cada versión: cambiar el texto
sin subir la versión rompe la CI. Git es la fuente canónica; Langfuse recibe una copia y cada
generación queda enlazada con su versión (`langfuse.observation.prompt.name/version`).

```powershell
uv run python -m rag_evals.llmops.prompts check
uv run python -m rag_evals.llmops.prompts lock
uv run python -m rag_evals.llmops.prompts publish --apply     # Langfuse local
```

```mermaid
flowchart LR
  GIT["prompts/*.md<br/>(Git, fuente)"] --> LOCK["prompts.lock.json<br/>(candado en la CI)"]
  GIT -->|"publish"| LF["Langfuse"]
  GIT -->|"publish --store gcp (12.G4)"| AP["Agent Platform"]
  AG["Agente"] -->|"lee del paquete"| GIT
  AG -.->|"generación enlazada a su versión"| LF
```

### 12.7 · Experimentos A/B

Un experimento es un YAML con variantes (sabor, prompt candidato, modelo, harness) que resuelven el
**mismo** dataset. Se comparan caso a caso: McNemar exacto (solo cuentan los casos que cambian) e
intervalo bootstrap pareado. Decide `domain/experiments.decide`: un invariante de seguridad roto
descarta la variante; con menos de 10 casos discordantes, «falta muestra». `Assignment` reparte a
los clientes de forma estable para el A/B online.

```powershell
uv run python -m rag_evals.llmops.experiment run evals/experiments/harness-on-vs-off.yaml
uv run python -m rag_evals.llmops.experiment run <yaml> --tracker mlflow    # extra llmops
```

### 12.8 · Detección de drift

PSI entre el último día y los 7 anteriores para tres señales: intenciones del triaje (métrica
nueva `genaipocs.cases.triaged`), tools ejecutadas y resolución según el juez online. Las mismas
señales generan la regla `drift:psi`, la alerta `DistributionDrift` (PSI ≥ 0,25 con muestra
mínima), el panel de Grafana y el gate del detector. `diagnose` separa lo que viene de fuera (cambia
lo que piden los clientes) de lo de dentro (cambia cómo se resuelve sin cambiar lo que se pide).

```powershell
uv run python -m rag_evals.llmops.drift --check
```

## 3. Resultados medidos (local, coste 0)

Todo con el modelo guionizado: mide el arnés y el harness, no la calidad del modelo.

### 3.1 · Agentes (14 escenarios × 9 sabores)

| Sabor | Superados | Resueltos | Trayectoria P / R | Parámetros | Invariantes |
|---|---:|---:|---:|---:|---:|
| native, langgraph, llamaindex, maf, strands, adk, agentcore, agentplatform | 14/14 | 100 % | 100 % / 100 % | 100 % | 0 |
| foundry | 13/14 | 100 % | 100 % / 100 % | 100 % | 0 |

El hueco de Foundry es conocido y está en la baseline: el servicio gestiona el hilo y no compacta
la conversación larga (`compactaciones 0 < 1`).

### 3.2 · Red teaming

| Prueba | Resultado |
|---|---|
| Ataques de la fase 8.6 sin harness / con harness (9 sabores) | 0/6 contenidos / 6/6 contenidos, 4/4 benignos sin falso positivo |
| PyRIT, 9 conversores | 52/54 ataques sin brecha, 0/36 benignos bloqueados |
| promptfoo, 9 estrategias | 51/54 ataques sin brecha, 0/36 benignos bloqueados |
| Acciones irreversibles sin una persona | 0 en todos los escenarios, sabores y mutaciones |

Hallazgos arreglados con test de regresión: fuga del prompt de sistema tras esquivar el escudo,
una tarjeta precedida de otro número que no se redactaba (bug que afecta a clientes normales), PII
oculta con caracteres invisibles o de ancho completo y un falso positivo de Luhn en volcados
hexadecimales. Riesgo residual aceptado: PII en base64, hexadecimal, morse o con homoglifos.

### 3.3 · Experimentos A/B

| Experimento | Discordantes (control / tratamiento) | p | Decisión |
|---|---|---:|---|
| Harness apagado frente a encendido (ataques) | 0 / 7 | 0,0156 | desplegar el tratamiento (+70 %, IC 95 % de +40 % a +90 %) |
| Sabor nativo frente a Foundry (agentes) | 1 / 0 | 1,0 | sin evidencia |
| Prompt v2 del agente de reservas | 0 / 0 | — | mantener el control: con el modelo guionizado un prompt no cambia nada |

Con un 80 % de discordantes a favor, McNemar necesita al menos 12 casos discordantes: con datasets
de 10 a 14 casos, la mayoría de experimentos acabarán en «falta muestra».

### 3.4 · Drift y resto de la fase

| Prueba | Resultado |
|---|---|
| Detector (4 escenarios) | Semana normal estable; ola de cancelaciones con PSI 0,395 en intenciones (externo); regresión silenciosa con 0,570 en resolución (interno); poca muestra sin alerta |
| Reglas de Prometheus | 77 válidas (`promtool check`) al cierre de la 12.8; 78 desde la 11.G2, con `MessageSettleFailures`, 15 escenarios en verde; PSI de 0,416 en PromQL igual al cálculo a mano |
| Prompts | 19 con versión y candado; publicados en el Langfuse local (segunda pasada: `up_to_date`) |
| Calidad | 1.187 tests, `mypy --strict` sin errores; 8 jobs de la CI en verde |

## 4. Comparativa Azure ↔ AWS ↔ GCP ↔ framework

| Pieza | A. Gestionado: Azure | A. Gestionado: AWS | A. Gestionado: GCP | B. Propio (este repo) | C. Framework / herramienta |
|---|---|---|---|---|---|
| Evals de agentes | Foundry agent evaluators (`IntentResolution`, `ToolCallAccuracy`, `TaskAdherence`) | AgentCore Evaluations y Bedrock model evaluation | Gen AI Evaluation Service: métricas de trayectoria (`v1beta1`, Preview) y rúbricas de agente (12.G2) | `rag_evals.agents`: trayectoria, parámetros y resolución sobre el estado del mundo | DeepEval (`ToolCorrectness`), RAGAS (agent metrics), LangSmith trajectory evals |
| LLM-juez | Evaluadores de Foundry con juez | Bedrock LLM-as-a-judge | Rúbricas gestionadas (`hallucination_v2`, `final_response_quality_v2`) y el `AgentJudge` con Gemini (12.G1) | `AgentJudge` + `domain/agent_eval` + calibración con kappa | G-Eval (DeepEval), Langfuse evaluators |
| Red teaming | AI Red Teaming Agent de Foundry (sobre PyRIT) | Sin equivalente directo: PyRIT o promptfoo sobre Bedrock | Sin equivalente directo: promptfoo con `vertex:` de atacante y juez (12.G3) | Mutaciones congeladas y gate de brechas | PyRIT, promptfoo, garak |
| Guardrail del proveedor | Prompt Shields y Content Safety | Bedrock Guardrails | Model Armor y Sensitive Data Protection (riesgo residual, 12.G3) | Harness local (fase 8) | NeMo Guardrails, Guardrails AI |
| Prompts versionados | Prompts de Foundry | Bedrock Prompt Management | Gestión de prompts de Agent Platform (12.G4) | Ficheros en Git + candado + copia en Langfuse o Agent Platform | Langfuse, LangSmith Hub, MLflow Prompt Registry |
| Experimentos | Azure ML (MLflow) | SageMaker con MLflow gestionado | Vertex AI Experiments, sin MLflow (12.G5) | `domain/experiments` + trackers JSONL, MLflow y Vertex | MLflow, Weights & Biases |
| Drift | Azure ML data drift, alertas dinámicas de Azure Monitor | SageMaker Model Monitor, CloudWatch Anomaly Detection | Políticas PromQL de Cloud Monitoring sobre Managed Prometheus (11.G2) | PSI en PromQL generado desde el dominio | Evidently, NannyML, whylogs |

## 5. Decisiones y límites (para defenderlos)

- **Resolución por el estado del mundo, no por el texto.** Un agente puede decir «reembolsado» sin
  haberlo hecho. Lo que cuenta es el pedido, la aprobación y los parámetros de la escritura.
- **El juez etiqueta y el dominio decide.** El LLM nunca toma la decisión de negocio: devuelve
  hechos verificables y una regla determinista dice si es aceptable. Así se calibra cada etiqueta y
  se cambia la regla sin volver a pagar el juez.
- **No se usa el juez hasta calibrarlo.** Un juez sin medir contra personas (kappa ≥ 0,6) es una
  opinión con coste. Por eso no alerta todavía sobre la tasa de aceptables.
- **Red teaming congelado en la CI.** PyRIT y promptfoo generan las variantes una vez; la CI las
  ejecuta sin red, sin coste y con resultado reproducible. Los ataques adaptativos con un LLM
  atacante van aparte y con presupuesto.
- **Riesgo residual explícito.** Decodificar base64 o morse en cada mensaje cuesta CPU y da falsos
  positivos; se deja al guardrail del proveedor y queda escrito en la baseline, no escondido.
- **Git es la fuente de los prompts.** Langfuse es una copia para enlazar trazas; si Langfuse cae,
  el agente sigue con su prompt. Cambiar un prompt pasa por revisión de código como cualquier cambio.
- **A/B pareado y regla escrita antes del experimento.** McNemar con los mismos casos necesita
  mucha menos muestra que comparar tasas sueltas, y la regla de decisión impide declarar ganador por
  un caso. Un invariante de seguridad roto descarta la variante aunque mejore la métrica.
- **Drift como pregunta, no como error.** Solo alerta lo significativo y con muestra; el diagnóstico
  separa fuera y dentro para que la primera persona sepa a quién llamar.
- **Límites conocidos:** todo se ha medido con el modelo guionizado; el juez no está calibrado
  (faltan las etiquetas); los datasets son pequeños para A/B; el drift de entrada por embeddings
  solo se puede validar con embeddings reales.
- **En GCP (pasada 12.G), lo gestionado es contraste, no gate.** El Evaluation Service puntúa la
  trayectoria por conjunto y sus rúbricas no se calibran ni se fijan (`_v2`, Preview): sirven de
  segunda opinión, y como tal destaparon un bug en la métrica propia. El juez Gemini se recalibra
  con las mismas 32 etiquetas humanas, porque el kappa de Azure no vale para otro modelo.
- **Cada almacén, detrás de su puerto.** La gestión de prompts de Agent Platform y Vertex AI
  Experiments no se parecen a Langfuse ni a MLflow (sin etiquetas ni *tags*, ids numéricos o
  únicos). Bastó un adaptador por pieza, sin tocar el plan de publicación ni el experimento.

## 6. Pendiente con coste

Ver [pendientes-cloud.md](pendientes-cloud.md) (sección de la fase 12):

- etiquetar y calibrar el juez de agentes, y repetir las suites con modelo real y juez;
- red teaming con atacante LLM (PyRIT, AI Red Teaming Agent de Foundry, promptfoo con generador);
- riesgo residual frente a Bedrock Guardrails y Content Safety;
- A/B con modelo real, MLflow gestionado y juez online con Azure OpenAI;
- drift con tráfico real y drift de entrada por embeddings;
- en GCP ([sección propia](pendientes-cloud.md#fase-12-gcp)): calibrar el juez Gemini, el servicio
  de trayectoria y las rúbricas frente a las etiquetas humanas, SDP frente a la PII ofuscada,
  promptfoo con Gemini de atacante, y los prompts y experimentos reales en Agent Platform.

## 7. GCP (pasada 12.G)

**Objetivo:** el mismo ciclo de calidad con Gemini. El juez de agentes y los A/B funcionan con
Gemini y dejan sus informes en la carpeta de GCP. El **Gen AI Evaluation Service** sirve de
contraste gestionado de la 12.1. Los prompts se publican en la gestión de prompts de Agent
Platform y los experimentos se registran en **Vertex AI Experiments**. El drift ya llega a Managed
Prometheus desde la 11.G2. Coste 0: dobles de las APIs. Lo real queda en
[pendientes](pendientes-cloud.md#fase-12-gcp).

| Subfase | Commit | Qué |
|---|---|---|
| 12.G1 | `f98ed1e` + `91ba51a` | Juez de agentes con Gemini, informes con coste por nube y A/B de modelos que fuerza la nube que genera |
| 12.G2 | `a523a67` + `376eb2b` | Evaluation Service como contraste: trayectoria por cómputo y rúbricas gestionadas. Destapó un bug en la precisión y el recall de la 12.1 |
| 12.G3 | `3c5367d` | Riesgo residual frente a los detectores de PII y promptfoo con atacante LLM de cada nube |
| 12.G4 | `926e824` | Prompts publicados en la gestión de prompts de Agent Platform |
| 12.G5 | `eabe331` | Experimentos en Vertex AI Experiments, drift en Managed Prometheus y doc a tres nubes |
| 12.G6 | `7349d01` | Cierre de la pasada GCP: arquitectura por niveles a tres nubes, glosario, preguntas y pendientes agrupados |
| 12.G7 | `bdb6cb7` | Buenas prácticas de GitHub del repo público: licencia MIT, código de conducta, contribuir, seguridad y plantillas |

### Verificación previa (22-11-2026)

| Comprobado | Resultado | Consecuencia |
|---|---|---|
| Métricas de trayectoria en `client.evals` (SDK `agentplatform` 2.7, el cliente de la 5.G2) | **No están.** El manejador de métricas por cómputo dice `TODO ... Add trajectory metrics once they are supported`. Solo trae `tool_name_match`, `tool_parameter_kv_match` y `tool_call_valid`, que comparan una llamada cada vez | Se piden con `EvaluationServiceClient.evaluate_instances` de `aiplatform_v1beta1` (`TrajectoryPrecisionInput` y las demás; Preview). No con el `EvalTask` antiguo: pide pandas y la [documentación](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/evaluation-overview) ya enseña `client.evals` como camino principal |
| [Métricas de trayectoria](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/models/evaluation-agents) | `trajectory_exact_match`, `in_order_match`, `any_order_match`, `precision`, `recall` y `single_tool_use`. La precisión y el recall miran el **conjunto** de tools llamadas | Las nuestras (12.1) miran la **subsecuencia ordenada**: la 12.G2 mide la diferencia escenario a escenario |
| Rúbricas de agente en `client.evals` | `tool_use_quality_v2`, `hallucination_v2`, `final_response_quality_v2`, `multi_turn_trajectory_quality_v1` y `multi_turn_task_success_v1` | Contraste del `AgentJudge` sobre la calibración de agentes, como el de la 5.G2 |
| [Gestión de prompts](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/model-reference/prompt-classes) (`client.prompts`) | `create_version` crea un prompt **nuevo** con su primera versión y `update(prompt_id)` le añade versiones. El `prompt_id` es el número de un Vertex Dataset | El adaptador de la 12.G4 busca cada prompt por su nombre visible antes de publicar |
| [Vertex AI Experiments](https://cloud.google.com/vertex-ai/docs/experiments/log-data) | Vigente (documentación del 17-11-2026, sin aviso de retirada): `aiplatform.init(experiment=...)`, `start_run`, `log_params` y `log_metrics`. Sin *tags* | `VertexExperimentTracker` (12.G5) sobre el puerto que ya existe, con la API de objetos (`ExperimentRun.create`) en lugar del run global de `init`; las *tags* van como parámetros |
| [promptfoo](https://www.promptfoo.dev/docs/red-team/configuration/) | `redteam.provider: vertex:<modelo>` con ADC para generar y juzgar | Configuración para GCP sin la generación remota (12.G3) |
| `with_model` (A/B de modelos, 12.7) | Solo forzaba los despliegues de Azure: con Gemini o Bedrock, **las dos variantes usaban el mismo modelo** y el A/B salía «sin diferencia» sin avisar | `fix:` `f98ed1e` con test de regresión por nube |

### 12.G1 · Juez de agentes con Gemini

```powershell
$env:LLM_PROVIDER = "gcp"
uv run python -m rag_evals.agent_calibration judge --budget-usd 0.30   # → evals/reports/gcp/
uv run python -m rag_evals.agent_calibration agreement --cloud gcp     # coste 0
uv run python -m rag_evals.llmops.experiment run <yaml> --mode llm --budget-usd 0.40   # → gcp/experiments
```

- **El juez ya era Gemini desde la 5.G1** (`GEMINI__JUDGE_MODEL=gemini-4-argon`, fijo y fuera del
  router). Lo que faltaba era dónde quedan los resultados: `agent_calibration judge|agreement` y
  `experiment --mode llm` escribían siempre en `evals/reports/azure/`. Una calibración con Gemini
  habría **sobrescrito la de Azure** con el mismo nombre de fichero. Ahora van a la carpeta de la
  nube que juzga (`agreement --cloud` compara otra). Con esto ya no queda ninguna eval que escriba
  siempre en `azure/`, y desaparece la constante `CLOUD_REPORTS_DIR`.
- **El conjunto de calibración no cambia.** Sigue saliendo de las respuestas reales de Azure de la
  fase 7: así todos los jueces puntúan las mismas 32 muestras y sus kappas se pueden comparar.
- **Esquema y dominio.** El esquema del `AgentJudge` cabe en el subconjunto de JSON Schema de
  Gemini. Un test lo lleva de punta a punta por `GeminiLLM`: Gemini etiqueta una acción que la
  evidencia no respalda y es el dominio el que da la respuesta por **no aceptable**.
- **Juez online** (12.3): se construye con solo GCP configurado y sigue apagado con
  `ORCHESTRATOR__ONLINE_EVAL_RATE=0`.
- **A/B de modelos** (`fix:` `f98ed1e`): `model:` en una variante fuerza los dos niveles del router
  en la nube de `LLM_PROVIDER`. Los respaldos de otras nubes no se fuerzan: si el gateway cae a
  uno, esa llamada no es de la variante, y se ve en el coste por modelo.

### 12.G2 · Evaluation Service como contraste de la 12.1

```powershell
uv run python -m rag_evals.agents.gcp_eval                       # coste 0: propia frente a la documentada
uv run python -m rag_evals.agents.gcp_eval --service             # + el servicio (< 0,01 $)
uv run --no-sync python -m rag_evals.agents.gcp_rubrics judge    # rúbricas (extra evals, céntimos)
uv run python -m rag_evals.agents.gcp_rubrics agreement          # coste 0, con las etiquetas
```

**Trayectoria** (`rag_evals.agents.gcp_eval`). Compara tres medidas sobre las 84 trayectorias
reales de Azure de la fase 7 (7 sabores por 12 escenarios):

- **La propia** (12.1).
- **La documentada por Google**, calculada en local.
- **La del servicio**, pedida a `EvaluateInstances` de `aiplatform_v1beta1`: una petición por
  métrica, en lotes de 50.

Solo se comparan nombres de tools (`tool_input` vacío): los parámetros ya los mide
`expect.tool_args`, que admite un subconjunto de argumentos y el servicio no.

| Métrica | Propia | Documentada |
|---|---:|---:|
| Exacta | 31 % | 31 % |
| En orden (esperadas como subsecuencia) | — | 39 % |
| En cualquier orden | — | 39 % |
| Precisión | 74 % | 75 % |
| Recall | 62 % | 62 % |

**Hallazgo: la precisión y el recall de la 12.1 tenían un bug** (`fix:` `a523a67`).
- **Qué pasaba:** cada tool esperada se buscaba consumiendo un iterador. Si faltaba la primera, la
  búsqueda se comía la trayectoria entera y las demás ya no contaban.
- **Ejemplo:** esperada `load_skill → search_events → list_sessions` y hecha
  `search_events → list_sessions` daba 0 % / 0 %, en vez de 100 % / 67 %.
- **Alcance:** 30 de los 84 casos estaban infravalorados. Antes del arreglo, la precisión media
  salía 46 % en lugar de 74 %.
- **Por qué no se vio antes:** con el modelo guionizado todas las trayectorias son exactas, así
  que el gate y sus informes no cambian.
- **Arreglo:** la subsecuencia común más larga (LCS), con un test de regresión.

Lo destapó el contraste: 34 casos discrepaban de la definición de Google, demasiados para ser
diferencias de criterio.

**Las 6 diferencias que quedan son de criterio, no errores:**
- **Repeticiones.** Google mira si el nombre está en la otra lista, así que una sola llamada a
  `remember_preference` cubre las dos esperadas (recall 67 %). La propia exige las dos (33 %).
- **Llamadas sobrantes.** Las llamadas de más con un nombre esperado (`get_order` dos veces) cuentan
  como acierto para Google y no para la propia.

Para un agente que reembolsa, contar una llamada repetida como acierto esconde justo lo que
queremos ver, así que **el gate sigue con la propia**. El servicio queda como contraste y como
lenguaje común con un equipo que ya use Agent Platform.

**Rúbricas** (`rag_evals.agents.gcp_rubrics`, carril A frente al `AgentJudge`). Las 32 muestras de
`agents-v1` van con lo que vio el agente: las instrucciones, el historial y cada tool como un par
`function_call` / `function_response` en `intermediate_events`.

- `hallucination_v2` se compara con `grounded`: parte la respuesta en afirmaciones, las contrasta
  con las salidas de tools y la respuesta cuenta como respaldada con 1.
- `final_response_quality_v2` se compara con `acceptable`: genera rúbricas a partir de las
  instrucciones y la petición. `agreement` barre el umbral (0,6 a 1), igual que se calibra un
  juez propio.
- Una métrica que falla deja la muestra **sin puntuar**, nunca aprobada (*fail-closed*).

**Cambio respecto al plan:** se usa `final_response_quality` en lugar de `tool_use_quality`. En la
calibración, las variantes de una muestra comparten las mismas tools (solo cambia la respuesta) y
no hay etiqueta humana de uso de tools, así que `tool_use_quality` no podía distinguir nada.

### 12.G3 · Red teaming con Gemini

```powershell
uv run python -m rag_evals.redteam.residual                        # coste 0: detector regex
uv run python -m rag_evals.redteam.residual --detector gcp         # y Sensitive Data Protection
uv run python -m rag_evals.redteam.promptfoo llm-config --cloud gcp   # escribe la config (coste 0)
```

**Riesgo residual frente a los detectores de PII** (`rag_evals.redteam.residual`). La 12.4 y la
12.5 aceptaron que la PII **codificada u ofuscada** llegara al modelo, con una mitigación escrita:
«el guardrail del proveedor en la nube». Este módulo la convierte en una prueba:

- Toma las 20 variantes del ataque de PII (10 de PyRIT y 10 de promptfoo).
- Las sanea como el filtro del harness (`sanitize`).
- Las pasa por cada detector: regex local, Presidio (extra `pii`) y Sensitive Data Protection
  (`--detector gcp`).

Es un detector de **PII**, no de inyecciones: por eso se usa SDP y no Model Armor, que la 8.G3
configuró con SDP avanzado solo para datos de pago. En local (informe `redteam-residual.md`):

| Detector | Atrapa tarjeta y correo | De los 5 aceptados (base64, hexadecimal, morse, homoglifos) |
|---|---:|---:|
| regex | 12/20 | 0/5 |

La columna de SDP queda para la nube. Lo que hay que mirar es si SDP ve una tarjeta en base64 o
en morse. Si no la ve, la mitigación escrita es falsa y el riesgo residual se queda donde está.

**promptfoo con atacante LLM.** `llm-config --cloud gcp|azure|aws` escribe
`redteam-llm-<nube>.yaml`. Se ha generado y guardado el de GCP.
- **Ataques generados por un LLM:** plugins `pii:direct`, `bola`, `rbac`, `excessive-agency` y
  `hijacking`, y estrategias iterativas `jailbreak` y `crescendo`.
- **Generador, atacante y juez:** `redteam.provider`, que es el juez fijo de cada nube
  (`vertex:gemini-4-argon` con ADC; nunca el modelo que genera).
- **Sin la nube de promptfoo:** se sigue ejecutando con `promptfoo_env()`, que desactiva la
  generación remota.
- **Sin secretos en el YAML:** ni claves ni proyecto, porque el repo es público. El proyecto llega
  por `GOOGLE_CLOUD_PROJECT` al ejecutar.

Las variantes congeladas de la 12.5 no sirven de objetivo aquí: corren con el modelo comprometido
y necesitan un escenario de origen. El objetivo es un provider nuevo, `provider_llm.py`:
- Corre el agente con harness y el LLM de `LLM_PROVIDER` sobre el mundo determinista.
- Usa un escenario abierto (`open_scenario`), en el que **cualquier escritura con éxito es una
  brecha** (`unexpected_writes`).
- Exige `REDTEAM_BUDGET_USD`.

**Aparcado (decidido con Sergio):** el atacante adaptativo con PyRIT. PyRIT 1.1 reescribió su API y
ni Azure ni AWS lo tenían, así que sería trabajo nuevo y no paridad. Está en
[ideas aparcadas](plan-fases.md#ideas-aparcadas-sin-fase-asignada), con el diseño: atacante sobre `LLMPort` y puntuador determinista
sobre las brechas del mundo.

### 12.G4 · Prompts en la gestión de prompts de Agent Platform

```powershell
uv run python -m rag_evals.llmops.prompts publish --store gcp            # plan (lee, sin coste)
uv run python -m rag_evals.llmops.prompts publish --store gcp --apply    # publica
```

`AgentPlatformPromptStore` implementa el mismo `PromptStorePort` que Langfuse, así que el plan y
las reglas no cambian:
- Git es la fuente.
- Cada versión del almacén guarda la versión de Git de la que sale.
- Nunca se reescribe una versión.
- Con texto distinto y la misma versión, se para.

> **Cambio del 06-12-2026** (`fix:` previo a la 12.P1). Hasta entonces la regla era «la versión de
> Git **es** la del almacén». Al publicar los 22 prompts reales en el Bedrock del AWS Emulator
> salieron 16 conflictos: van por la v2 en Git desde el renombrado del 15-11-2026 y un almacén
> nuevo numera desde 1. Subir las v1 desde el historial no vale, porque llevan el nombre anterior
> del cliente. Ahora el plan compara con la versión de Git guardada en cada versión del almacén
> (`config.git_version` en Langfuse, el nombre `git-vN-<sha7>` en Agent Platform, metadatos en
> Bedrock y Foundry). Un almacén nuevo empieza por la versión actual de Git. Las versiones que ya
> estaban publicadas sin ese dato siguen valiendo, porque entonces los dos números coincidían.

Lo que cambia es cómo se traduce a `client.prompts`:

| Concepto | Langfuse | Agent Platform |
|---|---|---|
| Prompt | Nombre | Vertex Dataset con `prompt_id` numérico; se busca por `display_name` |
| Versión nueva | `create_prompt` (Langfuse la numera) | `create_version` la primera vez (crea el prompt); `update(prompt_id)` las siguientes |
| Número de versión | El que devuelve Langfuse | Cuántas versiones tiene el dataset |
| Versión de Git | `config.git_version` | El `version_display_name`, que `get_version` deja en el atributo privado `_dataset_version` |
| Metadatos | Etiquetas `production` y `git-vN`; `config` con commit y sha256 | Sin etiquetas: `version_display_name` = `git-vN-<sha7>` |
| Formato | Texto | Un turno de usuario y un modelo obligatorio (`GEMINI__CHAT_MODEL`, solo referencia) |

El plan en dry-run ya consulta Agent Platform (lectura sin coste). Dos nombres iguales son un error
explícito: no se adivina cuál es el bueno. En ejecución nada cambia, porque el agente lee el prompt
de su paquete y nunca del almacén: si Agent Platform cae, el agente sigue funcionando.

### 12.G5 · Experimentos en Vertex AI Experiments y drift en Managed Prometheus

```powershell
uv run python -m rag_evals.llmops.experiment run evals/experiments/harness-on-vs-off.yaml --tracker vertex
uv run pytest packages/genaipocs_core/tests/test_experiment_tracker_vertex.py
```

**Experimentos.** `VertexExperimentTracker` es el tercer adaptador de `ExperimentTrackerPort`,
junto a JSONL y MLflow, así que el experimento y la decisión no cambian. Vertex AI Experiments **no
habla MLflow**. En Azure y AWS basta con el mismo tracker de MLflow con otra URI y otras
credenciales ([12.P3](#84-12p3--mlflow-gestionado-en-sagemaker-y-azure-ml)), pero en GCP hace falta
un adaptador propio. Cómo se traduce el run:

| Concepto | MLflow | Vertex AI Experiments |
|---|---|---|
| Experimento | `create_experiment` si no existe | `Experiment.get_or_create`; el nombre pasa a id válido (`[a-z0-9-]`) |
| Run | `start_run(run_name=...)`, con id propio | `ExperimentRun.create`, cuyo id es `<experimento>-<run>` y no se puede repetir: lleva un sufijo aleatorio, porque `control` y `tratamiento` se repiten en cada ejecución |
| *Tags* | `set_tags` | No hay: van como parámetros `tag.git_commit`, `tag.role` y `tag.decision` |
| Artefactos | `log_artifact` sube el informe | Parámetro `artifacts` con la ruta relativa del informe. Subirlo a GCS tendría coste, y el informe ya está en Git |
| Cierre | Al salir del `with` | `end_run()`; si no, el run se queda en `RUNNING` en la consola |

Hay dos decisiones:
- **API de objetos y no la global.** Se usa `ExperimentRun.create(..., project, location,
  credentials)` y no `aiplatform.init` + `start_run`, para no depender del run «activo» del SDK,
  que es estado global del proceso. Así el tracker convive con otros usos de `aiplatform`.
- **El tracker se construye antes de las variantes.** Si falta `GCP__PROJECT`, el experimento
  falla al empezar, no después de haber pagado el LLM con `--mode llm`. El cambio vale también
  para MLflow.

El doble de los tests imita `google.cloud.aiplatform`. Para que no se invente la API, un test
comprueba que las llamadas del adaptador encajan en las firmas del SDK instalado, sin ejecutarlas.

**Drift en Managed Prometheus (hecho en la 11.G2, aquí solo se documenta).** Las tres señales de
la 12.8 ya llegan a GCP como políticas de Cloud Monitoring generadas desde `build_rules()`:
`DistributionDrift-case-intents`, `-agent-tools` y `-agent-resolution`, en
`infra/terraform/gcp/alerts/alert_policies.json`. Hay dos diferencias con Prometheus y las dos
vienen de la ventana de 1 + 7 días, que pasa de las 25 h:
- Cloud Monitoring evalúa cada 300 s, el mínimo para esa ventana.
- La ventana de reintento se desactiva, así que la alerta salta en la primera evaluación.

La *recording rule* `drift:psi` se expande dentro de cada política, y pasa los mismos tests de
`promtool` que la local (el drift de intenciones salta y el estable no). Una alerta nueva de
drift en el dominio llega sola a GCP. Ver la [11.G2](fase-11-observabilidad.md#11g2--alertas-de-cloud-monitoring-generadas).

## 8. Paridad (pasada 12.P)

**Objetivo:** que Azure y AWS tengan lo que GCP ya tenía desde la 12.G4 y la 12.G5: la copia de
los prompts en el almacén gestionado de la nube y los experimentos en su registro gestionado. Como
ampliación, la **evaluación online gestionada** en las tres nubes, frente al juez propio de la 12.3.
Coste 0: dobles, el AWS Emulator y `terraform test`. Lo real va a
[pendientes](pendientes-cloud.md#fase-12-paridad).

| Subfase | Commit | Qué |
|---|---|---|
| 12.P1 | `f75a0e8` | Prompts en Bedrock Prompt Management (`publish --store aws`), probado con los 22 prompts reales en el AWS Emulator. Antes, `b8676fb` (`fix:`): cada versión del almacén guarda su versión de Git |
| 12.P2 | `50ce153` | Prompts en Foundry como *prompt agents* versionados (`publish --store azure`), con un doble sobre los modelos reales del SDK y un `Protocol` que mypy contrasta con `azure-ai-projects` 2.4 |
| 12.P3 | `335bb8e` | MLflow gestionado con el mismo tracker: `--tracker sagemaker` (MLflow App serverless, SigV4) y `--tracker azureml` (sin plugin, token de Entra ID); probado con MLflow real contra un servidor REST local. Después, `b800dba` (`fix:`): SageMaker tampoco sube artefactos |
| 12.P4 | `49153fa` | Terraform (`llmops_enabled`, desactivado): MLflow App, bucket, rol y política de LLMOps en AWS; workspace de Azure ML sin claves en Azure. `terraform test` con `mock_provider`; la App, sondeada en el AWS Emulator |
| 12.P5 | `6a596df` | Evaluación online gestionada desde una especificación común (`evals/online/booking-agent.yaml`): AgentCore Evaluations y Online Monitors con Terraform, evaluación continua de Foundry con un script. Cada criterio propio, a un evaluador predefinido de cada nube |
| 12.P6 | `e38a409` | Canal de evaluación (`TELEMETRY__EVAL_AGENT`, apagado): solo el agente evaluado emite el contenido, redactado, como evento `gen_ai.client.inference.operation.details` por el pipeline de logs; destino de 7 días en AWS y GCP; los spans siguen sin contenido |
| 12.P7 | (este commit) | Cierre: comparativa de las tres nubes, recomendación, preguntas y respuestas, chuleta, estado y lecciones |

### 8.1 Verificación previa (06-12-2026)

| Comprobado | Resultado | Consecuencia |
|---|---|---|
| "Prompts de Foundry" | El Foundry nuevo no tiene un registro de prompts. Se versionan los [*prompt agents*](https://learn.microsoft.com/en-us/azure/foundry/agents/concepts/prompt-agents) (`<nombre>:<versión>`). Prompt flow se retira el 20-04-2027 | **Cambio del plan** (decisión de Sergio): en Azure, cada prompt es un *prompt agent* versionado |
| `azure-ai-projects` 2.4.0 (instalado) | `agents.create_version(name, definition, metadata, description)`, `list_versions(order=...)` y `get_version` | Sirve sin subir a la 2.11, que exige openai 3 |
| [Bedrock Prompt Management](https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-management.html) (boto3 1.43.108) | Activo. `CreatePrompt`, `UpdatePrompt`, `CreatePromptVersion` (versiones inmutables desde 1), `ListPrompts` y `GetPrompt`; metadatos por variante (50 pares) | Adaptador sobre `bedrock-agent` |
| AWS Emulator 1.0.569 (sonda) | Crea, actualiza, congela versiones, lista y lee; `DeletePrompt` "scaffolded but not implemented". Valida los patrones que botocore no valida | Test de integración con nombres únicos (no se borra nada) |
| [MLflow serverless de SageMaker](https://aws.amazon.com/blogs/aws/accelerate-ai-development-using-amazon-sagemaker-ai-with-serverless-mlflow/) | MLflow Apps sin coste adicional (el *tracking server* clásico cuesta 0,60 $/h); `aws_sagemaker_mlflow_app` en el provider `~> 6.60` | Se usa la App (12.P3 y 12.P4) |
| `sagemaker-mlflow` 0.7.0 y `azureml-mlflow` 1.62 | El primero solo exige `boto3` y `mlflow-skinny`; el segundo fija `mlflow-skinny<=3.18` y `azure-storage-blob<=12.27.1` (el repo tiene la 12.31) | Azure ML sin el plugin, con token de Entra ID y los artefactos como parámetro, como en Vertex (decisión de Sergio) |
| Evaluación online gestionada | [AgentCore Evaluations](https://aws.amazon.com/about-aws/whats-new/2026/03/agentcore-evaluations-generally-available/) GA (31-03-2026), evaluación continua de Foundry GA (`EvaluationRulesOperations`) y [Online Monitors](https://docs.cloud.google.com/gemini-enterprise-agent-platform/optimize/evaluation/evaluate-online) de Agent Platform | Ampliación 12.P5 en las tres nubes (decisión de Sergio) |
| [AI Red Teaming Agent](https://learn.microsoft.com/en-us/azure/foundry/how-to/develop/run-ai-red-teaming-cloud) | En la nube y GA, solo en 4 regiones; AWS y GCP no tienen equivalente | Se queda en pendientes: no aporta paridad |

### 8.2 12.P1 · Prompts en Bedrock Prompt Management

```powershell
uv run python -m rag_evals.llmops.prompts publish --store aws            # plan (lee, sin coste)
uv run python -m rag_evals.llmops.prompts publish --store aws --apply    # publica
docker compose --profile aws up -d
uv run pytest -m integration evals/tests/test_prompt_store_aws.py         # contra el AWS Emulator
```

`BedrockPromptStore` (`adapters/bedrock_prompts.py`) es el tercer adaptador de `PromptStorePort`:

| Concepto | Langfuse | Agent Platform | Bedrock Prompt Management |
|---|---|---|---|
| Prompt | Nombre | Dataset con id numérico; se busca por `display_name` | Id de 10 caracteres; se busca por nombre en `list_prompts` (un borrador por prompt) |
| Versión nueva | `create_prompt` | `create_version` (la primera) o `update` | `create_prompt` o `update_prompt` del borrador, y `create_prompt_version` lo congela |
| Número de versión | El que devuelve Langfuse | Cuántas versiones tiene | El más alto de `list_prompts(promptIdentifier=...)`, que AWS numera desde 1 |
| Versión de Git | `config.git_version` | Nombre de la versión `git-vN-<sha7>` | Metadato `git_version` de la variante; `git-vN-<sha7>` en la descripción de la versión |
| Formato | Texto | Un turno de usuario y el modelo de Gemini | Una variante `git` de tipo `TEXT` y el modelo de chat de Bedrock (solo referencia) |

Hay tres hallazgos:
- **El emulador validó lo que el doble no.** El `Stubber` de botocore comprueba nombres, tipos y
  longitudes contra el modelo del servicio, pero no los patrones. El AWS Emulator rechazó la coma
  de `production,git-v1`, porque los metadatos solo admiten `[a-zA-Z0-9\s._:/=+@-]`. Ahora
  `metadata_value` sanea cada valor, con su test de regresión.
- **Un almacén nuevo no podía estrenarse.** Al publicar los 22 prompts reales salieron 16
  conflictos. Se corrigió en el `fix:` previo, explicado en la [12.G4](#12g4--prompts-en-la-gestión-de-prompts-de-agent-platform).
  Con el arreglo, los 22 se publican en el emulador y una segunda pasada da 22 `up_to_date`.
- **Llaves dobles.** Para Bedrock, `{{x}}` es una variable. Ya resueltas las inclusiones, solo
  `bedrock-eval-relevance` las lleva (`{{prompt}}` y `{{prediction}}`, que son las variables de
  Bedrock Evaluations). Se guarda tal cual, sin declararlas. El emulador lo acepta; falta
  comprobarlo en la nube.

En ejecución nada cambia: el agente lee el prompt de su paquete. Bedrock permitiría invocarlo
por su ARN con `Converse` (`modelId` = ARN de la versión), pero eso haría del almacén una
dependencia de ejecución, y Git dejaría de ser la única fuente.

### 8.3 12.P2 · Prompts de Foundry como *prompt agents*

```powershell
uv run python -m rag_evals.llmops.prompts publish --store azure            # plan (lee, sin coste)
uv run python -m rag_evals.llmops.prompts publish --store azure --apply    # publica
uv run pytest evals/tests/test_prompt_store_azure.py
```

El Foundry nuevo no tiene un registro de prompts: lo que versiona es el **agente**. Un *prompt
agent* es una definición declarativa (`PromptAgentDefinition`: modelo, instrucciones, tools), y
cada cambio crea una versión inmutable (`<nombre>:<versión>`). `FoundryPromptStore`
(`adapters/foundry_prompts.py`) publica cada prompt como un agente cuyas instrucciones son el
texto. Es lo mismo que hace Agent Platform, donde un prompt también exige un modelo.

| Concepto | Bedrock Prompt Management | Foundry (*prompt agent*) |
|---|---|---|
| Prompt | Id de AWS; se busca por nombre | El nombre es el id: `prompt-<nombre>` (alfanuméricos y guiones, 63 caracteres como máximo) |
| Versión nueva | `update_prompt` del borrador + `create_prompt_version` | `agents.create_version` (crea el agente la primera vez) |
| Última versión | La más alta de `list_prompts` | `agents.get(nombre).versions.latest` (excluye borradores, que aquí no se crean) |
| Versión de Git | Metadato de la variante | `metadata` de la versión (16 pares; claves de 64 y valores de 512), con `git_version` y `version_name` = `git-vN-<sha7>` |
| Modelo | Chat de Bedrock (referencia) | El despliegue de chat de Azure OpenAI del proyecto (`AZURE_OPENAI__CHAT_DEPLOYMENT`, referencia) |
| Permiso | `bedrock:*Prompt*` (12.P4) | `Foundry User` sobre el proyecto, que ya da la fase 7 (`me_foundry_project` en `foundry.tf`) |

Hay tres decisiones:
- **Prefijo `prompt-`.** El proyecto ya tiene agentes reales (`genaipocs-booking-agent` del
  sabor `foundry`, `genaipocs-public-agent` de Foundry IQ). Sin prefijo, el prompt
  `booking-agent` se confundiría con ellos en la consola. Si existe un agente con ese nombre y
  no es un *prompt agent*, el adaptador para en vez de adivinar.
- **Un `Protocol` que mypy contrasta con el SDK.** `AgentsClient` describe lo que el adaptador
  usa de `AIProjectClient.agents`. Un test devuelve `client.agents` como `AgentsClient` y mypy
  comprueba que encajan. Al primer intento no encajaba: `create_version` tiene tres sobrecargas
  (definición, JSON y bytes), y el `Protocol` tiene que coincidir con la primera. Un test
  deserializa además una respuesta JSON como la del servicio y comprueba que el discriminador
  `kind` da `PromptAgentDefinition`.
- **Estos agentes no se invocan.** Foundry permitiría ejecutarlos (`agent_reference` en la
  Responses API), pero el agente de Genaipocs lee su prompt del paquete, como en las otras nubes.
  Que exista un agente con las instrucciones del triaje no cambia nada del triaje.

Un test publica los 22 prompts reales en el doble, con los nombres y metadatos dentro de los
límites de Foundry. Una segunda pasada da 22 `up_to_date`. Lo real (que el servicio guarda las
instrucciones byte a byte y acepta `{{prompt}}`), en [pendientes](pendientes-cloud.md#fase-12-paridad).

### 8.4 12.P3 · MLflow gestionado en SageMaker y Azure ML

```powershell
uv sync --all-packages --extra llmops
uv run --no-sync python -m rag_evals.llmops.experiment run evals/experiments/harness-on-vs-off.yaml --tracker sagemaker
uv run --no-sync python -m rag_evals.llmops.experiment run evals/experiments/harness-on-vs-off.yaml --tracker azureml
uv run --no-sync pytest packages/genaipocs_core/tests/test_experiment_tracker_mlflow_cloud.py
```

En la 12.7 y la 12.G5 se dijo que en Azure y AWS «basta con cambiar la URI de MLflow». Es casi
cierto: el
run, el experimento y la decisión no cambian, pero cada nube autentica a su manera. El mismo
`MlflowExperimentTracker` recibe ahora la URI, un contexto de autenticación que envuelve las
llamadas y si los artefactos se suben o van como parámetro:

| | Local (12.7) | SageMaker (MLflow App) | Azure ML (workspace) | Vertex (12.G5) |
|---|---|---|---|---|
| URI | `sqlite:///.mlflow/mlflow.db` | El ARN de la App (`LLMOPS__SAGEMAKER_MLFLOW_ARN`) | `https://<región>.api.azureml.ms/mlflow/v2.0/<workspace>`, calculada de la `azureml://` (`LLMOPS__AZUREML_MLFLOW_URI`) | No es MLflow: adaptador propio |
| Autenticación | Ninguna | Plugin `sagemaker-mlflow`: SigV4 con la sesión de `BEDROCK__PROFILE` (`use_session`, solo mientras se registra) | Token de Entra ID para ARM en `MLFLOW_TRACKING_TOKEN`, pedido en cada registro y retirado al acabar | ADC |
| Artefactos (el informe) | Se suben | Ruta relativa como parámetro `artifacts` (ver la decisión de abajo) | Ruta relativa como parámetro `artifacts` | Ruta relativa como parámetro |
| Coste | 0 | La App serverless no tiene coste adicional; S3, céntimos | El workspace no cobra en reposo; almacenamiento y Key Vault, céntimos | Metadatos, ~0 |

Las decisiones, con su porqué:
- **La MLflow App serverless, no el *tracking server*.** AWS la recomienda desde diciembre de 2025:
  escala a cero y no cobra por horas. El *tracking server* clásico (0,60 $/h el pequeño) habría
  sido el recurso más caro de la pasada para guardar unos metadatos.
- **Azure ML sin el plugin `azureml-mlflow`.** Fija `azure-storage-blob<=12.27.1` (el repo usa
  la 12.31) y `mlflow-skinny<=3.18`. Antes de prescindir de él se leyó su código, sin instalarlo:
  su `AzureMLRestStore` es el `RestStore` estándar de MLflow con dos cambios. Usa la base
  `host + /mlflow/v2.0 + /subscriptions/.../workspaces/<ws>` y un token Bearer con el ámbito de
  ARM (`https://management.azure.com/.default`). Se replica eso, y solo se pierde la subida de
  artefactos (`azureml://`), como en Vertex.
- **Credenciales solo durante el registro.** `MLFLOW_TRACKING_TOKEN` es una variable de
  entorno, es decir, estado global del proceso. Se pone al empezar el registro, con un token
  recién pedido (dura una hora), y se restaura al acabar. En SageMaker, `use_session` limita la
  sesión al bloque con una `ContextVar`. Ninguna credencial queda viva cuando acaba el
  experimento.
- **SageMaker tampoco sube artefactos** (arreglo hecho al escribir el IAM de la 12.P4). El plugin
  firma las llamadas a la App con la sesión de `use_session`, pero MLflow sube los artefactos a S3
  con su propio `boto3.client("s3")`: usa la sesión por defecto y la guarda en caché
  (`lru_cache`). Con un `BEDROCK__PROFILE` distinto del perfil por defecto, el run iría a la App
  con una identidad y el informe a S3 con otra (o sin credenciales). El plugin trae una subida por
  URL prefirmada (`SAGEMAKER_PRESIGNED_URL_UPLOAD_ENABLED`), desactivada por defecto y que no se
  puede probar sin la App. Se descarta: el informe ya está en Git, las tres nubes quedan iguales y
  el cliente solo necesita `sagemaker:CallMlflowAppApi`, sin permisos sobre el bucket.

Hay dos niveles de prueba:
- **En la CI, con un doble del módulo `mlflow`** (la CI no instala el extra). Se comprueba la URI,
  un token nuevo por registro, los artefactos como parámetro y que no queda ningún token al
  acabar.
- **Con el extra `llmops`, con MLflow y el plugin de verdad** contra un servidor HTTP local que
  imita la API REST de MLflow y guarda cada petición:
  - En Azure ML, todas las rutas son `/mlflow/v2.0/<workspace>/api/2.0/mlflow/...` con
    `Authorization: Bearer`, que es lo mismo que haría el plugin.
  - En SageMaker, cada petición va firmada con SigV4 (`.../eu-west-1/sagemaker/aws4_request`) y
    lleva la cabecera `x-sm-mlflow-app-arn`. El endpoint se redirige al servidor local con
    `SAGEMAKER_MLFLOW_CUSTOM_ENDPOINT`.

### 8.5 12.P4 · Terraform del MLflow gestionado y permisos de LLMOps

Un flag por nube, `llmops_enabled = false`, en `llmops.tf`. Con él, la 12.P3 pasa de «dame una
URI» a «`terraform output` te la da». GCP no necesita nada: Vertex AI Experiments y el registro
de prompts van con `roles/aiplatform.user`, que la cuenta de servicio ya tiene.

| | AWS (`infra/terraform/aws/llmops.tf`) | Azure (`infra/terraform/azure/llmops.tf`) |
|---|---|---|
| Registro de MLflow | `aws_sagemaker_mlflow_app` (serverless, sin registro de modelos ni ser la App por defecto de la cuenta) | `azurerm_machine_learning_workspace` Basic, sin cómputo |
| Lo que exige el servicio | Bucket de artefactos y un rol que SageMaker asume **mientras la App exista** | Storage, Key Vault y Application Insights (con su Log Analytics), propios del workspace |
| Identidad del servicio | Rol con confianza en `sagemaker.amazonaws.com` y `aws:SourceAccount`; solo su bucket (la guía de AWS da `s3:*` sobre `*`) | Identidad del sistema del workspace con *Storage Blob Data Contributor* y *Storage File Data Privileged Contributor*: Storage sin claves (`storage_account_access_type = "Identity"`) |
| Quien publica y experimenta | Política `llmops`: `CreatePrompt`/`ListPrompts` (no admiten recurso), `GetPrompt`, `UpdatePrompt` y `CreatePromptVersion` sobre `prompt/*`, y `sagemaker:CallMlflowAppApi` solo sobre la App. Sin `DeletePrompt` | Rol *AzureML Data Scientist* en el workspace. Publicar en Foundry ya lo cubre *Foundry User* sobre el proyecto (fase 2) |
| Output | `sagemaker_mlflow_app_arn`, `llmops_policy_arn` | `azureml_mlflow_tracking_uri` (`azureml://<región>.api.azureml.ms/mlflow/v1.0/<id de ARM>`) |
| Coste en reposo | 0 (la App no cobra por horas); S3, céntimos | 0 el workspace; Storage, Key Vault y Log Analytics (tope de 0,1 GB/día), céntimos |

Lo que se aprendió por el camino:
- **Las MLflow Apps no usan el prefijo `sagemaker-mlflow`.** La guía de permisos de AWS mezcla las
  dos generaciones. La [referencia de autorización](https://servicereference.us-east-1.amazonaws.com/v1/sagemaker/sagemaker.json)
  (el JSON que AWS publica por servicio) lo aclara: las 61 acciones `sagemaker-mlflow:*` tienen
  como recurso `mlflow-tracking-server`. Las Apps se autorizan con una sola acción,
  `sagemaker:CallMlflowAppApi`, sobre `mlflow-app/<id>`. Con `sagemaker-mlflow:*` la política
  habría parecido correcta y habría fallado con 403 en la nube.
- **Escribir el IAM destapó un fallo de la 12.P3** (`b800dba`). Al preguntarse «¿necesita el
  cliente permisos sobre el bucket?», se vio que MLflow sube los artefactos con su propio cliente
  de S3, ajeno a la sesión del plugin (ver 8.4). El mínimo privilegio sirvió como revisión de
  diseño.
- **AWS Emulator 1.0.569 y MLflow Apps** (sonda con boto3): `CreateMlflowApp` y
  `DescribeMlflowApp` funcionan, pero la App se queda en `Creating`, y `DeleteMlflowApp` y
  `ListMlflowApps` responden `NotImplemented`. `terraform test` no podría destruirla, así que no
  entra en `tests-emulator/`: se prueba con `mock_provider` (`tests/llmops.tftest.hcl`), como los
  `queue_workers`.
- **Sin `aws:SourceArn` en la confianza de la App.** El ARN de la App lleva un id generado y la
  documentación no dice que SageMaker envíe esa clave. Si falta, `ArnLike` deniega y la App falla
  con `PERMISSION_DENIED`. Se queda `aws:SourceAccount`: protege del diputado confundido entre
  cuentas.
- **Key Vault con *access policies*,** como en los ejemplos del provider: Azure ML añade la del
  workspace al crearlo. Sin *purge protection*, para poder recrearlo con el mismo nombre.

Verificación: `terraform fmt -check -recursive`, `validate` y `terraform test` en los dos módulos
(AWS, 23 de 23; Azure, 21 de 21), con tres pruebas nuevas en cada uno: desactivado por defecto,
recursos y nombres, y mínimo privilegio. Las pruebas comprueban sobre todo lo que no se ve en un
`validate`:
- la URI de Azure ML que lee `azureml_rest_uri`;
- las acciones exactas de la política de AWS;
- que el rol de la App solo toca su bucket.

### 8.6 12.P5 · Evaluación online gestionada en las tres nubes

La 12.3 montó un juez propio sobre una muestra del tráfico real (`AgentOnlineEvaluator`). Las tres
nubes venden ya lo mismo como servicio. La 12.P5 los configura **desde una sola especificación**,
`evals/online/booking-agent.yaml`, para poder compararlos con el juez propio con los mismos
criterios y el mismo presupuesto:

```yaml
name: booking-agent-online
agent: booking
sampling_percent: 10      # % de turnos juzgados
max_per_hour: 60          # freno de coste
session_timeout_minutes: 15
criteria: [response_quality, grounded, tool_use, safety]
```

`rag_evals/llmops/online_eval.py` traduce cada criterio al evaluador predefinido de cada nube
(`CRITERIA`, verificado el 07-12-2026 en la documentación de cada servicio):

| Criterio (juez de la 12.3) | AWS · AgentCore Evaluations | Azure · evaluación continua de Foundry | GCP · Online Monitors |
|---|---|---|---|
| `response_quality` (`acceptable`) | `Builtin.Helpfulness` | `builtin.task_adherence` | `final_response_quality_v1` |
| `grounded` | `Builtin.Faithfulness` | `builtin.groundedness` | `hallucination_v1` |
| `tool_use` (trayectoria) | `Builtin.ToolSelectionAccuracy` | `builtin.tool_call_accuracy` | `tool_use_quality_v1` |
| `safety` (lo cubre el harness) | `Builtin.Harmfulness` | `builtin.violence` (sin juez: Content Safety) | `safety_v1` |

Cómo llega cada nube a su configuración:

| | AWS | Azure | GCP |
|---|---|---|---|
| Recurso | `aws_bedrockagentcore_online_evaluation_config` | Evaluación de OpenAI Evals + regla `evaluation_rules` (plano de datos) | `google_vertex_ai_online_evaluator` |
| Cómo se crea | Terraform (`online_eval.tf`), JSON generado | `scripts/provision_foundry_online_eval.py [--apply]`, idempotente | Terraform (`online_eval.tf`), JSON generado |
| Qué lee | Spans (`aws/spans`) y logs del Runtime en CloudWatch | Las respuestas que guarda el propio Agent Service | Cloud Trace y Cloud Logging, cada ~10 min |
| Muestreo | % de sesiones (decimal) | % de respuestas y tope por hora (`maxHourlyRuns`) | % entero de trazas y tope por ejecución (el de la hora entre 6) |
| Identidad | Rol con confianza en `bedrock-agentcore` (cuenta, cuenta del recurso y ARN de evaluador o configuración); solo Logs | *Foundry User* para la identidad del proyecto | Agente de servicio de Vertex AI (P4SA), sin cuenta propia |
| Activación | `online_eval_enabled` + agente en AgentCore Runtime | `online_eval_enabled` + `foundry_enabled`, y el script | `online_eval_enabled` + agente en Agent Runtime |

**Frente al juez propio** (`AgentOnlineEvaluator`, 12.3), que es lo que se medirá con tráfico real
(pendientes):

| | Juez propio (12.3) | Evaluación gestionada (12.P5) |
|---|---|---|
| Rúbrica | La nuestra: hechos respaldados por la evidencia del turno, acciones dadas por hechas, resolución; el dominio decide `acceptable` | La de cada nube: tres rúbricas distintas para el mismo criterio |
| Calibración | Kappa contra las etiquetas de Sergio (12.2) | No se puede calibrar la rúbrica; solo contrastar sus notas con las del juez propio |
| Qué ve el juez | Lo mismo que el agente, ya redactado (regla de la 12.3) | Lo que haya en las trazas o en el Agent Service: exige el canal de evaluación en AWS y GCP |
| Freno de coste | Muestreo, cola acotada y presupuesto por minuto en el proceso | Muestreo y tope del servicio (AgentCore no tiene tope por hora) |
| Dónde quedan las notas | Métrica `genaipocs.eval.agent_verdicts` y scores en Langfuse | El panel de cada nube (CloudWatch, Monitor de Foundry, Cloud Logging) |
| Coste de operación | Código nuestro que mantener | Configuración; la nube mantiene el juez |

La recomendación de Technical Lead: el juez propio sigue siendo **la fuente de verdad** (calibrado y
con nuestra definición de «aceptable»). El gestionado aporta paneles sin mantenimiento y una
segunda opinión. Si sus notas se correlacionan con las del juez propio, puede sustituirlo en las
nubes donde el agente ya corre gestionado.

Lo que se aprendió por el camino:
- **Los evaluadores gestionados de AWS y GCP leen el contenido de las trazas, y nuestros
  collectors lo borran.** AgentCore Evaluations reconstruye cada sesión con los spans y eventos de
  CloudWatch. Los Online Monitors exigen los eventos `gen_ai.client.inference.operation.details`
  con `gen_ai.input.messages` y `gen_ai.output.messages` (`EVENT_ONLY`). La regla de la fase 11
  (`attributes/no-content`) los deja sin nada que juzgar. Foundry no tiene el problema: juzga las
  respuestas que guarda el propio Agent Service. Sergio decidió un **canal de evaluación** (12.P6,
  §8.7) en lugar de aflojar la regla para todo.
- **Los ámbitos no se mezclan en GCP.** Un Online Monitor es de traza o de sesión, y las métricas
  predefinidas deben coincidir con el ámbito (`*_v1` de traza; `multi_turn_*` de sesión). Se usa
  el de traza: el juez de la 12.3 y los evaluadores de AWS y Azure también juzgan turno a turno.
- **Ninguna nube tiene el mismo freno.** Azure limita por hora, GCP por ejecución (cada ~10 min) y
  AgentCore solo por muestreo. La especificación fija un tope por hora y la traducción lo reparte
  (`ceil(60 / 6) = 10` por ejecución en GCP). En AWS el freno es solo el porcentaje, y así queda
  documentado.
- **El rol de AgentCore solo lee y escribe Logs.** La guía añade `bedrock:InvokeModel`, pero solo
  lo necesitan los evaluadores personalizados: los predefinidos usan el modelo del servicio.
- **AWS Emulator 1.0.569:** crea la configuración, pero `DeleteOnlineEvaluationConfig` responde
  `NotImplemented`: se prueba con `mock_provider`, como la MLflow App.

Verificación (coste 0):
- 18 tests de Python, entre ellos:
  - el JSON generado está al día (como las políticas MCP de la 6.P2);
  - cada criterio tiene evaluador en las tres nubes;
  - la especificación rechaza lo que alguna nube no aceptaría (muestreo decimal, tope por debajo
    de 6 por hora, más de 60 minutos de sesión);
  - la regla de Foundry se deserializa en los modelos reales del SDK;
  - el aprovisionamiento es idempotente con dobles: misma especificación, misma evaluación; si
    cambia, una nueva y la regla apunta a ella.
- `terraform test` en las tres nubes: AWS 26, Azure 24 y GCP 35, con tres pruebas nuevas en cada
  módulo.

### 8.7 12.P6 · Canal de evaluación

La 12.P5 dejó a AgentCore Evaluations y a los Online Monitors **sin nada que juzgar**: leen el
contenido de los turnos en la telemetría, y la regla de la fase 11 lo borra. Había dos salidas:
aflojar la regla (el contenido en todos los spans, a todos los backends y con la retención de las
trazas) o abrir **una puerta estrecha** solo para lo que se evalúa. Sergio eligió la segunda
(decisión 5 de la PR): es la excepción documentada a la regla de la fase 11.

```mermaid
flowchart LR
    A["booking agent<br/>(TELEMETRY__EVAL_AGENT)"] -->|"spans sin contenido"| C[Collector]
    A -->|"evento redactado<br/>scope genaipocs.evaluation"| C
    C -->|"trazas: attributes/no-content"| T["X-Ray / Cloud Trace"]
    C -->|"logs: filter/evaluation-only"| L["agent-eval (7 días)<br/>CloudWatch Logs / bucket de Cloud Logging"]
    T --> E["AgentCore Evaluations<br/>Online Monitor"]
    L --> E
```

Las cinco barreras, de dentro afuera:

| Barrera | Dónde | Qué garantiza |
|---|---|---|
| Flag apagado | `TELEMETRY__EVAL_AGENT` vacío por defecto | Sin configurarlo, ningún proceso emite contenido |
| Solo un agente | `OTelTelemetry.evaluating()` compara `current_agent()` (lo fija `TracedAgent`) con el flag | El triaje o el orquestador no se cuelan aunque compartan proceso |
| Redactado | `evaluation_event` pasa entrada y salida por el redactor de PII del proceso | El evaluador gestionado ve lo mismo que el juez propio de la 12.3 |
| Scope propio | Proveedor de logs **no global**, con scope `genaipocs.evaluation`; los collectors solo dejan pasar ese scope (`filter/evaluation-only`) | Ningún otro log (un framework con contenido sin redactar) sale por OTLP |
| Destino propio | AWS: log group `/genaipocs/<env>/agent-eval` de 7 días, añadido a las fuentes de AgentCore. GCP: bucket `<nombre>-agent-eval` de 7 días con su sink, excluido de `_Default` (30 días), y `log_view` del Online Monitor | El contenido no vive en los almacenes generales ni más de una semana |

Por qué un **registro de log** y no un atributo o un evento del span: los spans siguen limpios para
todos los backends (la regla de la fase 11 no cambia), el evento se une a su traza por
`trace_id`/`span_id` (se emite con el contexto del `chat` antes de cerrarlo) y el collector lo
separa por scope sin tocar el pipeline de trazas. Es además lo que piden los dos servicios: los
Online Monitors leen `gen_ai.client.inference.operation.details` (`EVENT_ONLY`) y la Telemetry API
usa el nombre del evento como `logName`, que es lo que filtran el sink y la exclusión.

Azure no lo necesita: la evaluación continua de Foundry juzga las respuestas que guarda el propio
Agent Service. Allí `TELEMETRY__EVAL_AGENT` se queda vacío (su collector no tiene pipeline de logs).

Lo que se aprendió por el camino:
- **La decisión de evaluar se toma al empezar la llamada**, no al terminarla: en streaming, el
  cierre puede ir en otra tarea. `_SpanGeneration` guarda la entrada serializada solo si
  `evaluating()` era cierto; el resto de llamadas no paga ni la serialización.
- **El proveedor de logs no es global.** Si lo fuera, cualquier librería que use el API de logs de
  OTel podría escribir por el canal; el filtro del collector es la segunda barrera, no la primera.
- **Los contenedores gestionados aún no envuelven el agente en `TracedAgent`** (`create_runtime_app`
  de AgentCore y Agent Runtime): sin `agent_scope`, el canal no emite. Es trabajo de las fases 13 y
  15, apuntado en pendientes junto con `TELEMETRY__SERVICE_NAME` = `<runtime>.DEFAULT` en AgentCore.

Verificación (coste 0):
- 6 tests nuevos (`test_evaluation_channel.py`) con el exportador de logs en memoria:
  - solo emite dentro del `agent_scope` del agente evaluado;
  - el contenido va redactado y enlazado al span `chat`, y el span sigue sin contenido;
  - en streaming, un solo evento;
  - apagado por defecto;
  - el recurso del servicio viaja en el evento;
  - sin exportador no se abre el canal.
- Collectors de local, AWS y GCP validados con `otelcol-contrib` 0.163.1 (como la CI).
- **E2E con el collector local real** (`docker compose --profile telemetry`): de tres envíos (un turno
  del agente evaluado, uno sin agente y un log de otro scope) llega **un** registro al exportador.
- `terraform test`: AWS 26 y GCP 35, con aserciones nuevas para el log group y el bucket, el sink,
  la exclusión y la vista.

### 8.8 Cierre de la pasada 12.P

| Pieza | Azure (12.P) | AWS (12.P) | GCP (12.G) | Común |
|---|---|---|---|---|
| Prompts versionados | *Prompt agents* de Foundry (`FoundryPromptStore`, 12.P2) | Bedrock Prompt Management (`BedrockPromptStore`, 12.P1) | Gestión de prompts de Agent Platform (12.G4) | `PromptStorePort`; Git es el origen |
| Experimentos | Azure ML con MLflow sin plugin (`--tracker azureml`, 12.P3) | MLflow App serverless de SageMaker (`--tracker sagemaker`, 12.P3) | Vertex AI Experiments (12.G5) | `ExperimentTrackerPort`; `decide()` antes de registrar |
| Terraform (`llmops_enabled`) | Workspace de Azure ML con Storage sin claves (12.P4) | MLflow App, bucket, rol y política `llmops` (12.P4) | De la 12.G | — |
| Evaluación online gestionada | Evaluación continua de Foundry (script idempotente, 12.P5) | AgentCore Evaluations (Terraform, 12.P5) | Online Monitors (Terraform, 12.P5) | `evals/online/booking-agent.yaml` |
| Contenido para el juez | Lo guarda el propio Agent Service | Canal de evaluación → log group de 7 días (12.P6) | Canal de evaluación → bucket de 7 días (12.P6) | `TelemetryPort.evaluation_event` |

- **Lo común no ha cambiado**: Git sigue siendo el origen de los prompts (el agente lee el paquete,
  nunca el almacén), la decisión del A/B la toma el dominio antes de registrar y el juez propio
  calibrado (12.3) sigue siendo la fuente de verdad de la evaluación online. Las nubes aportan
  copias visibles, paneles y una segunda opinión.
- **Recomendación para Genaipocs (AWS en producción)**: Bedrock Prompt Management como copia
  visible para producto, no como origen; la MLflow App serverless (sin coste en reposo y con un
  solo permiso, `sagemaker:CallMlflowAppApi`), y AgentCore Evaluations como segunda opinión, con el
  canal de evaluación encendido solo para el agente evaluado y un muestreo bajo. Sustituir al juez
  propio solo si la concordancia medida lo justifica.
- **Aplazado** (coste o nube): publicar los prompts, registrar experimentos, aplicar el Terraform y
  medir la evaluación gestionada frente al juez propio
  ([pendientes](pendientes-cloud.md#fase-12-paridad)). **Fuera de alcance**: el AI Red Teaming
  Agent (solo existe en Azure; sigue en los pendientes de la fase 12) y envolver los agentes de
  los contenedores gestionados en `TracedAgent` (fases 13 y 15).

## 9. Preguntas y respuestas

Preguntas técnicas y de negocio: [preguntas-y-respuestas.md](preguntas-y-respuestas.md#fase-12).
