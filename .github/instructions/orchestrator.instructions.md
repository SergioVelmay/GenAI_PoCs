---
applyTo: "services/orchestrator/**,packages/genaipocs_core/src/genaipocs_core/domain/orchestration.py,packages/genaipocs_core/src/genaipocs_core/application/orchestration/**,packages/genaipocs_core/src/genaipocs_core/ports/cases.py,packages/genaipocs_core/src/genaipocs_core/adapters/postgres/cases.py,packages/genaipocs_core/src/genaipocs_core/adapters/postgres/outbox.py,packages/genaipocs_core/src/genaipocs_core/ports/outbox.py,packages/genaipocs_core/src/genaipocs_core/ports/intake.py,packages/genaipocs_core/src/genaipocs_core/application/outbox.py,packages/genaipocs_core/src/genaipocs_core/application/case_intake.py,packages/harness/src/harness/rules/case_reply.py"
description: "Orquestación multi-agente: Triaje → Reembolsos / Creativo / Conocimiento (fase 9)."
---

# Orquestación multi-agente (fase 9)

## Contratos (no romperlos)

- El LLM clasifica y el dominio enruta: `domain/orchestration.py` (`ROUTES` total sobre `SupportIntent`, `CaseStatus` con transiciones, `CaseEnvelope`, `CaseOutcome`). `customer_id` sale del sistema de correo; el pedido del sistema manda sobre el extraído.
- Traspaso mínimo: `render_handoff` (hechos + resumen, sin email ni `customer_id`); identidad en `tool_context(envelope)`. Serialización con `envelope_to_payload`/`envelope_from_payload` (rechaza rutas que contradicen `ROUTES` con `InvalidHandoffError`).
- Todo especialista cumple `SpecialistAgent.handle(envelope) -> CaseOutcome`, se ejecute en proceso, por cola o por A2A.

## Especialistas (`orchestrator/specialists/`)

- Reembolsos y Conocimiento: `AgentSpecialist` sobre cualquier sabor de `booking_agent` (`create_agent`), con `guarded_executor` + `guarded_agent` de la fase 8. Agente nuevo por caso (`thread_id = case_id`). El estado sale del turno (`outcome_from_turn`): `stop_reason != "answer"` → escalado; `AgentTurn.approvals` → pendiente de aprobación.
- Mínimo privilegio en `specs.py`: Reembolsos sin catálogo ni memoria de escritura; Conocimiento sin `request_refund`; solo Conocimiento escribe preferencias.
- Creativo: workflow, no agente (`draft_case_reply` + `submit_case_reply` de `harness/rules/case_reply.py`): plantilla por audiencia (cliente/partner), sin promesas de reembolso, y siempre aprobación humana antes de enviar (`send_case_reply`).
- Composición: `build_specialists(SpecialistDeps)`; `build_approval_service` combina las tools que solo ejecuta un revisor.
- Tests y demos: `orchestrator.testing` (`local_world`, `support_email`, `Outbox`).

## LangGraph (`graph.py`, `supervisor.py`, `checkpoints.py`)

- `RouterGraph`: triage → arista condicional por `envelope.specialist` → subgrafo del especialista → `human_review` (`interrupt`) si queda pendiente. `thread_id = case_id = case_<email_id>`. Estado solo con JSON plano (`*_to_payload`).
- `start(email)` es idempotente (duplicado = estado actual) y reanuda un caso a medias; `review(case_id, reviewer, approve)` valida antes de reanudar. En el nodo, una decisión inválida vuelve a pausar (no lanzar: LangGraph guarda los valores de reanudación). Nada con efectos antes de `interrupt`.
- `RetryPolicy` solo para `LLMTransientError`; reintentar un especialista es seguro porque las aprobaciones son idempotentes.
- `SupervisorGraph` (comparativa): el LLM elige la siguiente intención; el dominio enruta, corta repeticiones y limita pasos.
- Revisión humana compartida por LangGraph y MAF: `review.py` (`parse_decision`, `apply_review`, `ReviewError`).
- PostgreSQL: `postgres_checkpointer` en el esquema `langgraph` (fuera de Alembic). En Windows, psycopg async necesita el bucle Selector: lo pone `conftest.py` de la raíz para los tests `integration`.

## A2A (`remote/`, `serve.py`)

- Servidor: `create_specialist_app` (a2a-sdk 1.x, JSON-RPC en `/a2a`, Agent Card pública en `/.well-known/agent-card.json`, `/health`). El traspaso va en un único DataPart; inválido = tarea `REJECTED`; resultado = artefacto `case_outcome`.
- Cliente: `RemoteSpecialist` cumple `SpecialistAgent`; comprueba el nombre de la Agent Card, el estado de la tarea y que el resultado es del mismo caso y especialista.
- OAuth (`remote/auth.py`): token de servicio (`sub` en `A2A__ALLOWED_CALLERS`, audience por especialista, scope `cases:handle`); sin token o audience incorrecto = 401, sin scope o llamante no permitido = 403. Sin `verifier` solo en tests en proceso. Quién puede llamar lo decide un `CallerPolicy` (`caller_policy(settings.a2a)`; `create_specialist_app(..., policy=...)`).
- GCP (9.G4, `A2A__IDENTITY=gcp`): ID tokens de Google. Verificador con el JWKS de Google (`GOOGLE_ISSUERS`, `aud` = *custom audience* del especialista); sin scope; el llamante es el `email` **verificado** y `A2A__ALLOWED_CALLERS` son emails de cuentas de servicio (si no, `caller_policy` falla). El orquestador obtiene el token con `a2a_token_source` (`bootstrap.py`) → `google_id_token_source` + `gcp_auth.google_id_token` (servidor de metadatos en Cloud Run; *impersonation* con `include_email` en local), cacheado hasta un minuto antes de caducar. Siempre en `Authorization` (con `X-Serverless-Authorization` Cloud Run quita la firma). Terraform: `infra/terraform/gcp/a2a.tf` (`a2a_enabled` + `a2a_image`, output `a2a_env`). Tests: `test_remote_gcp.py` con tokens "tipo Google" firmados en local.
- Contenedores: `services/orchestrator/Dockerfile`, perfil `agents` (8201-8203). `build_specialist` construye solo lo que necesita cada contenedor (el Creativo no carga conocimiento). Prueba sin coste: `uv run python scripts/a2a_smoke.py`.

## Asíncrono (`async_flow.py`, `worker.py`, `intake.py`, `cases.py`)

- Coreografía por eventos: `support.emails` → `TriageHandler` → `case.triaged.<especialista>` → `SpecialistHandler` → `case.outcomes`; revisión con `CaseReviewService`. Topics con prefijo opcional (`CaseTopics`) para aislar tests y entornos. `correlation_id = case_id` en cada evento.
- Estado en `CaseStore` (`ports/cases.py`; `InMemoryCaseStore`, `PostgresCaseStore`, migración 0006 `support_cases`): alta única por email y transiciones compare-and-set. El triaje **reclama** el caso (`received`) antes de llamar al LLM; una primera entrega que lo encuentra reclamado se descarta y una reentrega (`delivery_count > 1`) lo retoma.
- Idempotencia: una primera entrega que encuentra el caso ya creado es una copia y se descarta; solo una reentrega (`delivery_count > 1`) retoma un triaje interrumpido (`received`); un caso `triaged` no se toca (su traspaso ya está en el outbox). Especialista ⇒ solo actúa si el caso sigue `triaged` y el traspaso coincide con el guardado. Mal formado, ruta inválida o traspaso alterado ⇒ `PermanentMessageError` (DLQ). El resto, transitorio (reintento del broker).
- **Transactional outbox (fase 10.5)**: los handlers no publican; pasan `events=[OutboxEvent(...)]` a `CaseStore.create/transition` y se guardan en la misma transacción (si el CAS falla, no hay evento). `OutboxRelay` (`genaipocs_core/application/outbox.py`) los publica con `FOR UPDATE SKIP LOCKED` y reserva por tiempo (at-least-once). En tests síncronos, `InMemoryCaseStore(InMemoryOutbox(deliver_to=bus))` publica al instante; sin `deliver_to`, se bombea con `OutboxRelay(...).drain()`. `topic_prefix` aísla relays por entorno o test.
- Revisión por evento con SLA (9.G5): Workflows (`infra/workflows/case_review.yaml`, `workflows.tf`) publica en `case.reviews` `{"kind": "decision", case_id, reviewer, approve, note}` o `{"kind": "sla_expired", case_id}`; `ReviewHandler` (rol `review`, sin LLM) aplica `CaseReviewService.review` / `.expire`. `expire` caduca la aprobación con `ApprovalService.expire` (sin ejecutar, idempotente, no deshace una decisión) y escala con `review_sla_expired`. Decisión tardía o repetida = se descarta; inválida = DLQ. Workflows no decide nada: un cambio en el YAML pasa por `test_case_review_workflow.py` (expresiones con `": "` entre comillas simples).
- Paridad (9.P1): **Step Functions** Standard (`infra/stepfunctions/case_review.asl.json`, JSONata, plantilla de `infra/terraform/aws/case_review.tf`) con `sqs:sendMessage.waitForTaskToken` + `TimeoutSeconds`; la arranca un **EventBridge Pipe** desde `case-outcomes` con filtro `pending_approval` y plantilla de solo ids (`case_review.pipe.json`, fuente única para Terraform y el test). Avisa en `case.review_requests` (`CASE_REVIEW_REQUESTS`) con el token; operaciones decide con `SendTaskSuccess`; reenvía solo `reviewer`/`approve`/`note` y pone `kind` y `case_id` (un revisor no redirige su decisión). El caso viaja en la entrada/salida de cada estado, sin `Assign` ni `$type` (huecos del AWS Emulator). Contrato en `test_case_review_state_machine.py`; E2E en el emulador en `test_case_review_sfn_emulator.py` (job `aws-emulator`).
- Workers por rol (`python -m orchestrator.worker [triage|refunds|creative|knowledge|review|relay]`; sin argumentos, todos, relay incluido), especialistas en proceso o A2A (`ORCHESTRATOR__SPECIALISTS`).
- Brokers (`ORCHESTRATOR__BROKER`): `rabbitmq` | `sqs` | `servicebus` | `pubsub` (9.G3). Con Pub/Sub, las suscripciones `<tema>.worker` del orquestador llevan **exactly-once** y ack deadline de 600 s (`pubsub.tf`; en el emulador, `PUBSUB__EXACTLY_ONCE=true`). Exactly-once solo evita reentregas tras un `ack` correcto: los duplicados al publicar (otro `message_id`) los sigue absorbiendo el `CaseStore`. Un `ack` rechazado se cuenta (`PubSubMessageBus.ack_failures`) y no tumba el bucle. Mientras el handler trabaja, el adaptador renueva el plazo con `modifyAckDeadline` a mitad de cada periodo hasta `PUBSUB__MAX_LEASE_S` (10.G1; `lease_extensions`, `lease_failures`; test `integration` `test_pubsub_lease.py`). Test `integration`: `test_async_pubsub.py` (emulador + PostgreSQL).

## MAF (`maf_workflow.py`)

- `MafCaseWorkflow`: mismo flujo con executors tipados, `add_switch_case_edge_group` (`Default` → `unroutable`) y `request_info` + `@response_handler`. Un `Workflow` nuevo por ejecución (`build()`); `review(run)` restaura desde `run.checkpoint_id`.
- Checkpoints en disco con `file_checkpoint_storage` (pickle con `CHECKPOINT_TYPES` permitidos; añadir ahí cualquier tipo nuevo que viaje entre executors). MAF solo avisa si no guarda un checkpoint: una pausa sin checkpoint lanza `CheckpointNotSavedError`.
- Debe dar el mismo resultado que `RouterGraph` con el mismo guion (`test_same_result_as_langgraph`).

## ADK (`adk_workflow.py`, fase 9.G1)

- `AdkCaseWorkflow`: workflow de grafo de ADK (`google.adk.workflow`), no un `LlmAgent` con `sub_agents` (ahí el traspaso lo decide el LLM). Misma API que `RouterGraph` (`start`, `review`, `get` → `CaseRun`). La ruta la fija el triaje con `ctx.route = envelope.specialist` (mapa de rutas en la arista; `DEFAULT_ROUTE` → `unroutable`); `RetryConfig(exceptions=[LLMTransientError])` en triaje y especialistas.
- Estado en la **sesión** de ADK (`session_id = case_id`, `user_id = orchestrator`): `email`, `envelope`, `outcome`, `triage_calls`, `pending_review` (`interrupt_id` + `invocation_id`), solo JSON plano. Cualquier réplica con el mismo `session_service` reanuda.
- Revisión: nodo `review` con `rerun_on_resume=True` que cede `RequestInput` (`review-<n>`); se reanuda con `review_answer(interrupt_id, decisión)` y la misma `invocation_id`. `resume_inputs` acumula respuestas: se usa la última; una inválida vuelve a pausar con id nuevo. Nada con efectos antes de una decisión válida.
- `start` es idempotente (pausado o terminado = estado actual) y, si un fallo dejó el caso a medias, reanuda la misma invocación sin mensaje (no repite el triaje). Paridad con LangGraph y MAF en `test_same_result_as_langgraph_and_maf`.
- PostgreSQL (9.G2): `postgres_session_service` (`checkpoints.py`) abre `DatabaseSessionService` con asyncpg y `search_path` en el esquema `adk` (tablas de ADK fuera de Alembic, como `langgraph`); el engine lo cierra el gestor. Test `integration`: `test_adk_postgres.py`.
