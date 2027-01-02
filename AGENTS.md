# AGENTS.md · GenAI_PoCs

Instrucciones para agentes de IA (GitHub Copilot y Claude Code). Lo que aplica siempre está aquí; el
detalle por área está en `.github/instructions/<area>.instructions.md` (fuente única: Copilot la carga
por `applyTo` y Claude Code por un puntero generado en `.claude/rules/`), y los procedimientos, en las
skills de `.claude/skills/*/SKILL.md` (las leen los dos). Visión general para personas: `README.md`.

## Contexto

- PoCs didácticas del stack completo de **sistemas agénticos GenAI** (RAG, tool calling, MCP, multi-agente, harness/guardrails, evals, observabilidad, seguridad, DevOps/LLMOps) en **Azure, AWS y GCP** (la pasada GCP por las fases 0–12 se cerró en la 12.G6; falta validarla en la nube: `docs/pendientes-cloud.md`; plan en `docs/fase-13-12-checkpoint.md#plan-gcp`).
- **Plan completo de fases** (objetivo, entregables, compromisos heredados e ideas aparcadas): `docs/plan-fases.md`. Es la fuente de verdad: no hace falta que Sergio pegue el plan de una fase.
- Usuario: **Sergio**. Objetivo: aprender, investigar y practicar el rol de **AI Technical Lead** de proyectos GenAI y agénticos en Genaipocs, y saber explicar y defender cada decisión.
- El rol es **50 % liderazgo técnico** (arquitectura, decisiones y trade-offs, calidad, equipo) y **50 % negocio y stakeholders** (impacto, coste/ROI, riesgos, priorización, comunicar a perfiles no técnicos).
- Perfil: 7+ años en IA solo sobre Azure (AI Foundry, AI Search, Container Apps, AKS, Functions, Bicep, Azure DevOps), Microsoft Agent Framework y FastMCP. **El rol pide AWS** (producción de Genaipocs): cada concepto se ancla en lo que conoce de Azure y se traslada a AWS. Aprendiendo también LlamaIndex, LangChain/LangGraph, Strands y Terraform.
- Cliente hipotético: **Genaipocs**, marketplace global de experiencias y eventos (~300 M de usuarios, producción en AWS), con usuarios internos (operaciones, soporte, partners) y una parte pública de alta escala.

## Reglas obligatorias

1. El cliente se llama **siempre "Genaipocs"**: código, comentarios, datos, commits, docs y chat. **Nunca** el nombre de la empresa real en que se inspira ni marcas comerciales de terceros (tampoco en ejemplos ni datos sintéticos). El hook `pre-commit` lo comprueba.
2. **Pedir confirmación** antes de: crear recursos cloud, `terraform plan/apply`, cualquier acción con coste, cualquier acción destructiva (borrar ficheros, ramas o volúmenes, `docker compose down -v`, `git restore`/`reset`; excepción: restaurar con `scripts/restore_latency_reports.py` informes de evals en los que solo cambian latencias), **instalar software** en el equipo, **aceptar licencias** (EULA) y regenerar `data/synthetic/`. **Commit y push a la rama de la fase, sin pedir permiso** (desde el 20-11-2026: `main` está protegida y Sergio revisa la PR antes de fusionarla): tras verificar cada paso, commit, push y CI, y **después informar** de lo hecho.
3. **Nunca secretos** en el repo: `.env` en local (ignorado), `.secrets/` para claves de desarrollo, OIDC en CI, Managed Identity / IAM Roles en la nube.
4. **Solo modelos cloud** (Azure AI Foundry, Amazon Bedrock y Gemini en Gemini Enterprise Agent Platform). Docker en local solo ejecuta infraestructura.
5. **Local y sin coste primero.** Lo que necesite nube o tenga coste se implementa (código e IaC) pero su ejecución se aplaza a `docs/pendientes-cloud.md`. La fase queda `✅ Hecha*`.
6. El LLM nunca toma decisiones de negocio: las toma el dominio (código determinista).
7. **Un `terraform apply` cada vez, revisado** (desde la 14 A.5): en primer plano y desde el fichero del `plan` leído; nunca en un bucle ni encadenado a otro paso, ni con un `timeout` más corto que la creación del recurso. Si el `plan` trae un `destroy` o un reemplazo no aprobado, **parar y preguntar**, también en la 14 A (el porqué, en `docs/fase-14-a-azure-creditos.md`, incidente de la 14 A.5).
8. **`main` está protegida** (ruleset `proteger-main`, sin bypass): nunca push directo a `main` ni merge de PRs. Se trabaja en una rama por fase y **Sergio revisa y fusiona la PR a mano**.

## Forma de trabajar

- Responder en **español** y con enfoque **didáctico**. Para cada fase: concepto → equivalencia con lo que Sergio conoce y comparativa **Azure ↔ AWS ↔ GCP ↔ framework** → implementación incremental y verificable → **parar para revisión** → **preguntas y respuestas (Q&A)** técnicas **y** de negocio/stakeholders (qué problema de Genaipocs resuelve, KPI, coste, riesgos, cómo explicarlo a un no técnico, qué priorizarías y qué dejarías fuera).
- **Tres carriles** cuando tenga sentido, con el mismo dataset y las mismas evals: **A. Gestionado** (Foundry Agent Service, Bedrock KB, AgentCore, RAG Engine, Agent Runtime...), **B. SDK nativo** (`azure-*`, `boto3`, `google-genai`/`google-cloud-*`), **C. Framework** (LlamaIndex, LangGraph, MAF, Strands, ADK).
- Ritmo: subfases pequeñas; tras cada una, verificar, commit + push + CI (skill `cerrar-subfase`), informar y esperar el "dale" para la siguiente. Skills: `iniciar-fase`, `retomar-fase`, `cerrar-subfase`, `cerrar-fase`, `explicar-concepto`.
- **Enfoque didáctico** (28-11-2026): docs, código y chat presentan el material como aprendizaje, repaso e investigación, o como test para probar; nunca como preparación de un proceso de selección.
- **Resultados medidos muy documentados** (08-12-2026; sobre todo en las fases 13, 14 y 15): cada prueba y comparativa en la nube queda en el doc de su fase con tablas de pocas columnas que se puedan capturar como imagen, iconos ✅ ❌ ⚠️, valores medidos con unidad (antes → ahora), el caso literal de "qué pasó" y "medido el <fecha>" (detalle en `.github/instructions/docs.instructions.md`).
- **Costes en euros** (08-12-2026, regla general para todas las fases y docs): todo coste calculado o mostrado (estimado o real, presupuestos y **topes**) va en **euros**, con el tipo de cambio y su fecha cuando la fuente esté en dólares. Los precios por millón de tokens que el proveedor publica en dólares pueden quedarse así como dato informativo. Desde la 14 A.4 el código calcula en dólares y muestra en euros con un único tipo (`COSTS__EUR_PER_USD`, `COSTS__RATE_DATE`); los topes son `--budget-eur` y `REDTEAM_BUDGET_EUR`, y los informes de la nube anteriores, en dólares, se convierten al citarlos. Forma: símbolo con el importe y en la cabecera que da la unidad (`0,91 €`, `Coste €`), código en identificadores (`cost_eur`, `EUR`) y la palabra en la prosa (`docs.instructions.md`).
- **Nada destructivo durante la 14 A** (08-12-2026): en la suscripción con créditos no se apaga, borra ni destruye nada (tampoco `*_enabled = false` + `apply`) hasta la subfase final de la fase (14 A.9, limpieza); así se mide además el coste pasivo. En las fases 13, 14 B y 15 (cuentas personales) sí: apagar y destruir al terminar cada sesión.
- **Topes de coste en la 14 A**: proponer topes amplios **en euros** (p. ej. 5 € por bloque de evals en lugar de 1 €) para medir el coste real completo; lo medido decide los topes de las fases 12, 14 B y 15.
- **Vocabulario de Sergio:** "dale" = empieza la subfase que acabas de proponer; "revisado" = visto bueno a lo informado (sigue valiendo, pero ya no hace falta para el commit). La revisión final la hace Sergio en la PR, lista para revisión, antes de fusionarla.
- **Ficheros temporales** (Claude Code, Git Bash): mensajes de commit con heredoc directo (`git commit -F - <<'EOF'`); cuerpo de la PR y scripts auxiliares en `.tmp/` dentro del repo (ignorado por Git), creados con la tool de edición. Nunca `$LOCALAPPDATA`, `$TEMP` ni rutas fuera del repo. Copilot (PowerShell 5.1, sin heredocs) usa también `.tmp/` (`.tmp/commit-msg.txt`).
- **Preguntas:** pocas, solo las que bloquean el paso actual, con la opción recomendada primero; decir explícitamente si una propuesta **cambia el plan** original; aparcar las dudas que no bloquean.
- Explorar y planificar antes de codificar cambios de varios ficheros. Antes de escribir contra una librería, leer **la API instalada** (firmas, código fuente; en Terraform, `terraform providers schema -json`): las versiones van por delante de lo que conoce el modelo.
- Dar evidencia, no afirmaciones: salida de los tests, comando ejecutado, enlace a la ejecución de la CI. Si la subfase arranca un servicio, probarlo de verdad (HTTP o E2E sin LLM), no solo los tests.
- **Variables de entorno:** si una implementación toca variables, **el agente alinea él mismo el `.env` local de Sergio** con `.env.example` (mismo orden, grupos y comentarios; añade las nuevas con su valor por defecto, actualiza comentarios, pasa al valor por defecto actual los que sigan exactamente en uno antiguo y conserva los demás valores de Sergio) y después le **informa** de qué ha cambiado (clave, bloque, si se añade o modifica y para qué). Sin mostrar nunca valores (comparar solo claves; diff con valores enmascarados), sin commitearlo y sin activar la nube por su cuenta: un valor con coste o que viene de `terraform output` se le propone, no se pone.
- **Tareas humanas** (etiquetar, revisar datos) que no bloquean: commit, apuntarlas en `docs/pendientes-cloud.md` y seguir.
- **Ramas y PR** (desde la 0.G): las ramas locales fusionadas no se borran nunca. Una rama por fase desde `main` actualizada (`fase/<N>` o `fase/<N>-g`, p. ej. `fase/0-g`), un commit por subfase al terminarla y verificarla, y una **PR en draft** abierta con el primer push (la CI corre en `pull_request`). Al cerrar la fase, la PR pasa a lista para revisión (excepción en las fases 13, 14 B y 15, 20-12-2026: la parte sin coste se fusionó antes y el resto sigue en una PR nueva desde la misma rama). `main` exige PR, el check `release-gate` y **merge commit** (squash y rebase desactivados: los docs citan hashes de commits que no deben reescribirse). Arreglos ajenos a la subfase, en un commit `fix:` aparte; un arreglo para devolver a verde la CI de la propia subfase entra en el flujo de `cerrar-subfase` y se informa.
- Tras cada push, **vigilar la CI hasta el final** e informar por job.
- Al terminar de usarlos, detener contenedores y emuladores para ahorrar recursos (`docker compose --profile <p> stop` para también el núcleo y las dependencias del perfil; sin `-v`).
- Coste: modelos baratos por defecto; AI Search **Basic y efímero** (Free no admite identidad gestionada y solo hay uno por suscripción); sin OpenSearch Serverless (S3 Vectors o pgvector); EKS/AKS/GKE solo efímeros; MSK Serverless y GCP Managed Kafka (cobran por horas) también; Vector Search y RAG Engine efímeros; alertas de presupuesto. **Presupuesto** (checkpoint P→13): la 14 A (va antes de la 13) gasta créditos gratuitos de una suscripción de Azure y puede dejar recursos creados para medir costes pasivos y activos; las fases 13 (AWS), 14 B (Azure) y 15 (GCP) usan las cuentas personales de Sergio con **10 € como máximo por fase** (30 € en total), sin entorno de producción y con una política de limpieza en Terraform: nada con coste sigue encendido entre sesiones (`docs/plan-fases.md#presupuesto-despliegues`).

## Sesiones y contexto

- **El contexto vive en el repo, nunca en el chat ni en la memoria del agente**: plan (`docs/plan-fases.md`), estado (tabla de abajo), subfases de la fase en curso (cuerpo de su PR draft), lo hecho (`docs/fase-N-*.md`), el porqué de las reglas (`docs/lecciones-aprendidas.md`). Lo que aprendas y deba sobrevivir a la sesión se escribe ahí, no en una memoria privada.
- **Una sesión por fase**, con todas sus subfases: arranca con `iniciar-fase` (fase nueva), sigue subfase a subfase en la misma sesión (un commit por subfase como mínimo, todos en la **PR de la fase**) y termina con `cerrar-fase`. Solo se abre una sesión nueva con `retomar-fase` si el contexto pasa del ~70 % o la fase se retoma otro día. Mensajes de arranque en `README.md` ("Sesiones de trabajo").
- Modelo: el Claude Opus más reciente. Si la sesión arranca en automático o cambia sola de modelo, parar antes de implementar y avisar.
- Exportaciones de chats antiguos: **nunca** dentro del repo (contienen el nombre real).

## Comandos

```powershell
uv sync --all-packages --locked                                 # dependencias (= CI; desinstala los extras: evals, pii, redteam, llmops)
uv run ruff check . ; uv run ruff format --check . ; uv run mypy ; uv run pytest   # calidad (= CI)
uv run pytest -m integration                                    # docker compose up -d + migraciones; Redis (scale), sqs, servicebus, pubsub, eventhubs y cosmos o se saltan
uv run alembic -c packages/genaipocs_core/alembic.ini upgrade head
uv run python scripts/generate_synthetic_data.py --scale small  # data/synthetic/ está en escala large: no regenerar sin preguntar
docker compose up -d                                            # PostgreSQL+pgvector, RabbitMQ
docker compose --profile observability|sqs|servicebus|pubsub|eventhubs|mcp|agents|scale up -d # Langfuse, colas, log Kafka, MCP, A2A, Redis
docker compose --profile aws up -d                              # AWS Emulator oficial :9297 (SQS, S3, S3 Vectors, IaC; G→13)
docker compose --profile azure up -d                            # Azurite (Blob) :10000 (subida del carril A de Azure; G→13)
docker compose --profile cosmos up -d                           # emulador vNext de Cosmos DB :8081 (EULA: COSMOS_ACCEPT_EULA=Y; 4.P4)
docker compose --profile telemetry up -d                        # collector, Jaeger :16686, Prometheus :9095, Grafana :3001
uv run python -m rag_evals.gate ; uv run python -m rag_evals.agents --check ; uv run python -m rag_evals.attacks --check ; uv run python -m rag_evals.multiagent --check   # gates de evals (coste 0)
uv run python -m rag_evals.redteam.mutations --check ; uv run python -m rag_evals.llmops.prompts check ; uv run python -m rag_evals.llmops.drift --check   # fase 12 (coste 0)
uv run python scripts/sync_agent_rules.py [--check]             # regenera .claude/rules desde .github/instructions
uv run python scripts/validate_mermaid.py [doc.md]              # diagramas Mermaid (antes: npm ci --prefix tools/mermaid); nunca npx
uv run python scripts/audit_dependencies.py                     # vulnerabilidades conocidas de uv.lock con la política aceptada (= CI, S.6)
uv run python scripts/check_threat_model.py [doc.md]           # tablas de seguridad (fase S): ninguna fila apunta a un test o fichero que no existe
uv run python -m cloud_sweeper [--apply]                         # inventario al cerrar la sesión (Azure, perfil aislado): qué borraría el barrido y por qué
```

Con un extra instalado (`uv sync --all-packages --extra pii`...), `uv run --no-sync` evita que el siguiente `uv run` lo desinstale.

## Arquitectura

- **Clean Architecture / Ports & Adapters** en `packages/genaipocs_core`: `domain/` (Python puro), `application/` (casos de uso), `ports/` (`typing.Protocol`), `adapters/` (`memory` para tests; `postgres`, `azure_*`, `bedrock*`...).
- Paquetes: `packages/genaipocs_core`, `packages/harness` (depende de core, nunca al revés), `evals/` (`rag_evals`). Servicios en `services/`: `ticketing_api`, `indexer`, `retrieval`, `mcp_servers`, `support_agent`, `booking_agent`, `orchestrator` (multi-agente, fase 9), `edge_api` (puerta pública, fase 10), `review_functions` (Durable Functions de la espera humana, 9.P2), `cloud_sweeper` (red de seguridad de costes: barrido por etiquetas y presupuesto, 14 A.9).
- Todo prompt vive en `<paquete>/prompts/*.md` con versión y candado (`prompts.lock.json`, fase 12.6): cambiar el texto exige subir la versión. Todo LLM pasa por `LLMPort` y el gateway (`adapters/llm_factory.build_gateway`). Toda tool, por `JournaledExecutor` + `GuardedExecutor`. Todo agente cumple `AgentRuntime`. Toda traza, por `TelemetryPort` (OpenTelemetry, fase 11).
- Configuración con Pydantic Settings, variables anidadas con `__` (`BEDROCK__REGION`), secretos `SecretStr`. Por defecto, todo local; con `APP_CONFIG__ENDPOINT` en el shell (nunca en el `.env`), las claves salen del almacén del entorno (App Configuration + Key Vault, 14 A.11) y pisan al `.env`.
- IaC: **Terraform** en `infra/terraform/{aws,azure,azure-identity,gcp}` (recursos con coste desactivados por defecto; estado local, no borrarlo). CI/CD: **GitHub Actions**.

## Convenciones

- Commits: Conventional Commits en español (`feat: fase 8.2 - ...`), mensaje desde fichero (`git commit -F <fichero>`), con el trailer **del agente que ha hecho el trabajo**: Copilot → `Co-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>`; Claude Code → `Co-authored-by: Claude <noreply@anthropic.com>`.
- Tests deterministas, sin red ni coste (adaptadores en memoria) y sin depender de variables del shell de quien los ejecuta. Lo que tiene coste exige `--budget-eur` (tope en euros) o dry-run por defecto (`--apply`).
- Docs de fase en `docs/fase-N-*.md` con la misma estructura. Las preguntas y respuestas viven solo en `docs/preguntas-y-respuestas.md` (una sección por fase; el doc enlaza a ella).
- `✅ Hecha*` = implementación cerrada, falta validación en cloud (desde el checkpoint 8→9, en las fases 2–8 falta AWS; y GCP en todas). No escribir "asterisco".
- Pasada GCP: subfases `N.G1`, `N.G2`... por fase (`feat: fase 3.G1 - ...`), con paridad total con Azure y AWS; cada una actualiza el doc de su fase y la columna GCP de la tabla de estado.
- Pasada de paridad: subfases `N.P1`, `N.P2`... por fase (`feat: fase 8.P1 - ...`, rama `fase/<N>-p`), con el alcance de `docs/conectores-candidatos.md#pasada-p`; cada una añade una sección "Paridad (pasada N.P)" al doc de su fase.
- Informes de evals que se regeneran al pasar los gates (`evals/reports/*`): si solo cambian latencias (p50/p95), se restauran siempre sin preguntar con `uv run python scripts/restore_latency_reports.py` (JSON y Markdown: comprueba que solo cambian claves `*_ms` o columnas `ms` de las tablas y, si no, no toca nada; `git restore` sigue en `ask`) y se informa; si cambian campos o resultados, entran en el commit.

## Entorno y problemas conocidos

- Windows, Docker Desktop (WSL2; si está parado, arrancarlo: no tiene coste), `gh` autenticado como `SergioVelmay`. Repo **público** `SergioVelmay/GenAI_PoCs` (desde el 09-11-2026): todo lo que se sube es visible, también el historial.
- **Shell según el agente.** Copilot: **PowerShell 5.1** (sin `&&`, `||`, heredocs; `$env:VAR = "..."`). Claude Code: **Git Bash** (`&&`, `export VAR=...`, `$USERPROFILE`). En los dos, editar ficheros con la tool de edición, nunca reescribiéndolos desde el shell (tildes: ver lecciones).
- El terminal integrado a veces mete un **carácter espurio** al inicio de un comando o se queda bloqueado y ejecuta después lo acumulado: no encadenar acciones destructivas detrás de pasos que puedan fallar, verificar el resultado (`git log -1`, `git status`) y no relanzar sin comprobar si ya se ejecutó.
- Git: la identidad del repo es **local** (`git config --local user.email`, la cuenta personal de los commits de `main`); la global es corporativa y no se toca. Hook `pre-commit` activo con `git config core.hooksPath .githooks`; necesita `.secrets/forbidden_terms.txt` (no versionado; sin él avisa y no bloquea).
- Desde el código, `127.0.0.1` y no `localhost` (IPv6 añade ~2 s por conexión). Excepción: URLs que abre el navegador (`NEXTAUTH_URL` y `LANGFUSE_S3_MEDIA_UPLOAD_ENDPOINT` de Langfuse se quedan en `localhost`).
- **Azure CLI aislada**: el perfil por defecto de `az` tiene sesiones de otra organización. En este repo, cada comando de Azure, Terraform o scripts con Entra ID se ejecuta con `AZURE_CONFIG_DIR` = `%USERPROFILE%\.azure-genaipocs` (Claude Code lo recibe de `.claude/settings.local.json`), y antes se comprueba `az account show`. Nunca `az login`/`az account set` sin esa variable. **En la 14 A**, perfil propio `%USERPROFILE%\.azure-genaipocs-14a` (exportarlo en cada comando: `settings.local.json` apunta al otro) y Terraform en el workspace `creditos` con `-var-file=creditos.tfvars`; de esa suscripción no se escribe en el repo ni el nombre, ni el tipo, ni IDs, ni el importe del crédito (`docs/fase-14-a-azure-creditos.md`).
- **gcloud aislado** (desde la 0.G): `CLOUDSDK_CONFIG` = `%USERPROFILE%\.gcloud-genaipocs` antes de cualquier comando de GCP, Terraform o scripts, y comprobar `gcloud config list`. Sin claves JSON de cuentas de servicio (ADC de usuario e *impersonation*).
- Verificar con **los mismos comandos que la CI** (p. ej. `terraform fmt -check -recursive`).
- **Si el modo automático bloquea una verificación inofensiva** (pasó tres veces con `npx` y Mermaid): no saltársela ni añadir otra regla de permisos; convertirla en herramienta del repo con versión fijada (`uv run ...`) y en paso de la CI, y apuntarlo en lecciones (10.G5).
- Si aparecen ficheros con cambios que no son de esta sesión: no guardarlos ni descartarlos sin analizarlos con Sergio.
- Más casos y su porqué: `docs/lecciones-aprendidas.md`.

## Estado de las fases

| Fase | Tema | Estado | GCP | Doc |
|---|---|---|---|---|
| 0 | Cimientos: monorepo, Clean Architecture, docker compose, datos sintéticos, CI | ✅ Hecha | ✅* | `docs/fase-0-cimientos.md` |
| 1 | SQL avanzado + `ticketing_api` | ✅ Hecha | ✅* | `docs/fase-1-sql.md` |
| 2 | Capa de modelos, LLM gateway, routing, prompt caching, coste | ✅ Hecha* | ✅* | `docs/fase-2-modelos.md` |
| 3 | Indexación event-driven, 3 carriles × 3 nubes | ✅ Hecha* | ✅* | `docs/fase-3-comparativa.md` |
| 4 | Retrieval avanzado y servicio RAG | ✅ Hecha* | ✅* | `docs/fase-4-retrieval.md` |
| 5 | Evals de RAG y gate en CI | ✅ Hecha* | ✅* | `docs/fase-5-evals.md` |
| 6 | Tool calling manual, servidores MCP, OAuth y MCP gateway | ✅ Hecha* | ✅* | `docs/fase-6-tools-mcp.md` |
| 7 | Un agente en 10 sabores y context engineering | ✅ Hecha* | ✅* | `docs/fase-7-agentes.md` |
| 8 | Agentic harness y guardrails | ✅ Hecha* | ✅* | `docs/fase-8-harness.md` |
| 8→9 | Checkpoint: CI, docs 0–2, README, AGENTS.md, conexión con Azure y pendientes de Azure de las fases 2–8 | ✅ Hecha | — | `docs/fase-9-8-checkpoint.md` |
| 9 | Multi-agente (Triaje → Reembolsos / Creativo / Conocimiento), A2A, asíncrono | ✅ Hecha* | ✅* | `docs/fase-9-multiagente.md` |
| 10 | Escala: backpressure, rate limiting, caché semántica, autoescalado por colas, carga | ✅ Hecha* | ✅* | `docs/fase-10-escala.md` |
| 11 | Observabilidad: OpenTelemetry GenAI, Langfuse, CloudWatch/X-Ray vs App Insights vs Cloud Trace | ✅ Hecha* | ✅* | `docs/fase-11-observabilidad.md` |
| 12 | Evals de agentes, red teaming, LLMOps (prompts versionados, A/B, drift) | ✅ Hecha* | ✅* | `docs/fase-12-evals-llmops.md` |
| 12→G | Checkpoint: glosario, arquitectura por niveles y plan de GCP | ✅ Hecha | — | `docs/fase-13-12-checkpoint.md` |
| G | **Pasada GCP** por las fases 0–12 (hechas todas, de la 0.G a la 12.G; en el README, `G.0`…`G.12`) | ✅ Hecha* | | `docs/fase-13-12-checkpoint.md#plan-gcp` |
| G→P A | Checkpoint: emuladores oficiales (AWS Emulator con el Terraform de AWS aplicado en la CI, Azurite, Service Bus 2.0.1) | ✅ Hecha | — | `docs/fase-13-g-checkpoint.md` |
| G→P B | Checkpoint B: índice del README por pasada GCP, conectores contrastados con el repo, pasada de paridad y cuentas revisadas (`docs/preparar-cuentas-cloud.md`) | ✅ Hecha | — | `docs/fase-13-g-checkpoint-b.md` |
| P | **Pasada de paridad**: Azure, AWS y GCP iguales antes de desplegar (subfases `N.P1`...). Hechas 2.P, 3.P, 4.P, 5.P, 6.P, 7.P, 8.P, 9.P y 12.P (PR #19 a #29; en el README, `P.2`…`P.12`); resumen de cada una en `docs/plan-fases.md#pasada-p` | ✅ Hecha* | — | `docs/conectores-candidatos.md#pasada-p` |
| P→13 | Checkpoint: índice del README por pasada (`G.N`, `P.N`; checkpoints `12→G`, `G→P A`, `G→P B`), lo que la pasada P deja a los despliegues, fase 14 partida en 14 A y 14 B (orden: 14 A → 13 → 14 B → 15), y presupuesto y limpieza de los despliegues; siguiente: **14 A** | ✅ Hecha | — | `docs/fase-13-p-checkpoint.md` |
| 14 A | Azure en una suscripción con créditos, **antes de la 13**: pendientes de Azure, costes pasivos y activos, red de seguridad, App Configuration + Key Vault, juez de agentes como gate; lo de pago borrado, RTO medido (14 min 17 s) y pasivo de 0,073 €/día (PR #32); siguiente: **S** y después **13** | ✅ Hecha* | — | `docs/fase-14-a-azure-creditos.md` |
| S | **Checkpoint de seguridad** (antes de la 13): modelo de amenazas OWASP LLM 2026 y Agentic 2026 con check en la CI, AI Act/RGPD/DORA, identidad del agente, inventario criptográfico, atacante adaptativo con PyRIT y Foundry, huecos baratos, art. 50, tope por conversación e interruptor de parada (S.1–S.6); OBO preparado para la 14 B; siguiente: **13** | ✅ Hecha* | — | `docs/fase-s-seguridad.md` |
| S→13 | Checkpoint: capa sin coste persistente en las tres nubes (1 € por nube y periodo de facturación; lo efímero, con 10 € por fase en Azure y GCP y 31 € al mes del crédito de AWS), 13, 14 B y 15 en paralelo con una sesión coordinadora y una por nube en su worktree, actividades de crédito de AWS e imágenes comunes en GHCR (PR #43); cerrado con la capa base de las tres nubes (PR #39) | ✅ Hecha | — | `docs/fase-13-s-checkpoint.md` |
| 13 | Despliegue en AWS con Terraform (ECS/EKS, Lambda, Bedrock, SQS, Aurora, OIDC) en `eu-north-1`: capa base de 1 € y lo efímero con el crédito del plan Free (31 € al mes); parte sin coste (13.1–13.3) fusionada en la PR #40, el resto en la PR #52 | En curso | | `docs/plan-fases.md` |
| 14 B | Despliegue espejo en Azure (ACA/AKS, Functions, Foundry, Service Bus, AI Search): capa base de 1 € y lo efímero con 10 €; parte sin coste (14 B.1–14 B.4) fusionada en la PR #42, el resto en la PR #50 | En curso | | `docs/plan-fases.md` |
| 15 | Despliegue espejo en GCP (Cloud Run/GKE, Agent Runtime, Pub/Sub, Cloud SQL/AlloyDB, Vector Search): capa base de 1 € y lo efímero con 10 €; parte sin coste (15.1–15.2) en la PR #41; 15.3, 15.4 y la parte local de la 15.5 en la PR #49; el resto (activar la CI y la 15.6 en adelante), en una PR nueva | En curso | | `docs/plan-fases.md` |
| 16+ | Extras: MLOps, recomendador, multi-región, FinOps, vLLM, text-to-SQL analítico | | | `docs/plan-fases.md` |

En la columna GCP, el código de la subfase de la pasada; pasa a `✅` (o `✅*`) al cerrarla.

Pendientes con coste de cada fase: `docs/pendientes-cloud.md` (recordárselos a Sergio cuando toque).
Capacidades del rol a cubrir: multi-agente con grafos, tool calling avanzado, harness y guardrails, RAG híbrido, context engineering + prompt caching + model routing, evals con métricas, Clean Architecture/DDD, asíncrono y colas, SQL avanzado, CI/CD + observabilidad y equivalencias Azure ↔ AWS ↔ GCP.
