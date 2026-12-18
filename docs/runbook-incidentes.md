# Runbook de incidentes · asistente y agentes de Genaipocs

Qué hacer cuando salta una alerta. Cada alerta de [genaipocs.rules.yml](../infra/local/telemetry/rules/genaipocs.rules.yml)
enlaza a su sección (`runbook_url`), y también las 36 políticas de Cloud Monitoring de GCP
([genaipocs.alerts.yml](../infra/terraform/gcp/alerts/genaipocs.alerts.yml) y `alert_policies.json`),
incluidas las que solo existen en GCP (backlog de Pub/Sub e ingesta de logs). Las reglas se generan
desde los SLO del dominio (`domain/slo.py`) con `scripts/build_observability.py`; no se editan a mano.

## Cómo se trabaja una alerta

1. **Reconocer** la alerta (quién la lleva) y abrir el canal del incidente si es una página.
2. **Medir el impacto** en el dashboard `Genaipocs · GenAI` (Grafana :3001 en local): qué plan, qué ruta, qué agente, desde cuándo.
3. **Ir del síntoma a la causa con una traza**: en Jaeger (:16686) buscar por `service.name` y por `error=true` o por el atributo de la sección; en Langfuse, si el problema es de calidad o de coste. Los logs JSON llevan `trace_id`: desde un error en los logs se salta a su traza. En la nube, la misma traza (mismo `trace_id`) está en X-Ray y CloudWatch (AWS), Application Insights (Azure) o Cloud Trace con los logs enlazados de Cloud Logging (GCP).
4. **Mitigar primero, arreglar después**: las palancas están en cada sección y casi todas son configuración (no hace falta desplegar código).
5. **Cerrar** con una nota corta: qué pasó, cuánto presupuesto de error se gastó, qué se cambia para que no se repita (postmortem sin culpables si fue página).

| Severidad | Qué significa | Respuesta |
|---|---|---|
| `page` | El presupuesto se acaba en horas o días a este ritmo (2 % en 1 h o 5 % en 6 h), o hay un riesgo de coste o de bloqueo inmediato | Alguien de guardia, ya |
| `ticket` | Se gasta más de lo sostenible, pero hay margen (10 % en 3 días) | En horario laboral |

## SLO

<a id="assistant-availability"></a>
### `assistant-availability` · preguntas sin respuesta

- **Qué mide**: preguntas admitidas en `/ask` y `/ask/stream` que no acaban en respuesta (5xx, 504 por presupuesto de tiempo, stream roto tras el 200). Objetivo 99,5 % en 28 días. Un 429 por abuso o un 503 por saturación no cuentan aquí.
- **Mirar**: panel *Errores del modelo por tipo*; `genaipocs.stream.errors`; en Jaeger, spans SERVER de `edge_api` con `error=true` y su `error.type` (`stream_model_unavailable`, `LLMDeadlineExceededError`).
- **Causas típicas**: proveedor con 429 o 5xx; presupuesto de tiempo corto para el modelo actual; retrieval caído (`RetrievalUnavailableError`).
- **Mitigar**:
  - Activar la degradación si no lo está (`EDGE__DEGRADE_ON_SATURATION=true`): mejor citas literales que un error.
  - Pasar a la cadena de respaldo (`LLM_GATEWAY__FALLBACK_PROVIDERS`, p. ej. `aws,gcp`).
  - Subir `EDGE__REQUEST_BUDGET_SECONDS` solo si el p95 del modelo ha subido de forma estable.

<a id="assistant-ttft"></a>
### `assistant-ttft` · el primer trozo tarda

- **Qué mide**: respuestas calculadas (sin caché) cuyo primer trozo llega en más de 1,5 s. Objetivo 95 %.
- **Mirar**: panel *TTFT por caché* y *Modelo p95 por despliegue*; `genaipocs.llm.time_to_first_token`; en la traza, el evento `gen_ai.first_token` del span `chat` frente a `genaipocs.first_chunk` del edge (si la diferencia es grande, el tiempo se va antes del modelo: retrieval o espera de cuota).
- **Causas típicas**: espera de cuota (bulkhead o TPM al límite), modelo potente donde bastaría el barato, prompt más largo tras un cambio.
- **Mitigar**: revisar el router (más tráfico al modelo barato), recortar contexto (menos fragmentos), más cuota o un segundo despliegue.

<a id="public-admission"></a>
### `public-admission` · rechazos por saturación al público

- **Qué mide**: peticiones del plan público rechazadas con 503 `shed`. Objetivo 99 %.
- **Mirar**: panel *Admisión por plan*; `/ready` del edge (`in_flight` frente a `capacity`).
- **Causas típicas**: pico de venta (festival), réplicas insuficientes, peticiones lentas que ocupan los huecos.
- **Mitigar**: escalar el edge (más réplicas; el estado ya está en Redis); revisar si la caché semántica está activa (`genaipocs.cache.lookups` por motivo); bajar el presupuesto de tiempo para liberar huecos antes.

<a id="assistant-not-degraded"></a>
### `assistant-not-degraded` · demasiadas respuestas degradadas

- **Qué mide**: respuestas servidas como citas literales porque el modelo estaba saturado. Objetivo 95 % sin degradar.
- **Mirar**: panel *Respuestas degradadas*; `genaipocs.llm.rejections` por motivo (`circuit_open`, `bulkhead`, `quota`).
- **Mitigar**: igual que la cuota del modelo (más TPM, otro despliegue, fallback). La degradación ya está protegiendo al usuario: es un ticket, no una página.

<a id="case-processing"></a>
### `case-processing` · casos que fallan en la cola

- **Qué mide**: entregas de casos (triaje, especialistas) con error o a la DLQ. Objetivo 99 %.
- **Mirar**: panel *Colas*; `messaging.process.duration` con `error.type`; en Jaeger, spans `process {cola}` con error (cada reintento es otro `process` bajo el mismo `send`). `error.type=dead_letter` = mensaje inválido.
- **Causas típicas**: modelo o especialista A2A caídos (transitorio, se reintenta); traspaso inválido tras un cambio de contrato (DLQ).
- **Mitigar**: si es transitorio, el broker reintenta con backoff; vigilar la DLQ. Si es la DLQ, revisar el contrato del traspaso y reencolar tras arreglarlo.

<a id="llm-calls"></a>
### `llm-calls` · fallos del proveedor

- **Qué mide**: llamadas al modelo con error (429, 5xx, cuota del cliente, circuito abierto). Los cortes del usuario (`CancelledError`) no cuentan.
- **Mirar**: panel *Errores del modelo por tipo*; estado del proveedor; `genaipocs.llm.rejections`.
- **Mitigar**: fallback de proveedor; bajar `LLM_GATEWAY__TOKENS_PER_MINUTE` si llegan 429 del proveedor (el cliente pide más de lo que hay); ampliar cuota.

## Operación

<a id="coste"></a>
### `LlmCostBudget` y `LlmCostRunaway` · gasto en modelos

- **Qué mide**: el ritmo de gasto proyectado a un día frente al presupuesto (`COST_BUDGET`, 20 $/día en el PoC). Ticket al 80 %; página al triple del presupuesto en 15 min.
- **Mirar**: panel *Coste por agente* y *Coste por modelo*; en Langfuse, las trazas más caras de la última hora.
- **Causas típicas**: un agente en bucle (`max_iterations` alto, una tool que siempre falla y el modelo reintenta), un cliente abusivo, un cambio de router que manda todo al modelo potente, la caché semántica caída.
- **Mitigar**: bajar el rate limit del plan afectado; desactivar el agente o la ruta (feature flag); forzar el modelo barato; revisar `genaipocs.guardrail.triggers` (un `max_calls` que se dispara mucho es un bucle).

<a id="outbox"></a>
### `OutboxBacklogGrowing` · los casos no avanzan

- **Qué mide**: más de 100 eventos sin publicar durante 10 min.
- **Mirar**: logs del relay (`Fallo del relay del outbox`); `last_error` en `outbox_events`; estado del broker.
- **Mitigar**: rearrancar el relay (`python -m orchestrator.worker relay`); si el broker rechaza, revisar credenciales y cuotas de la cola. Los eventos no se pierden: están en la base de datos.

<a id="mensajeria"></a>
### `MessageSettleFailures` · el broker rechaza confirmaciones o renovaciones

- **Qué mide**: más de 0,01 rechazos/s durante 10 min de `ack`, `nack` o `modack` (la renovación del plazo, el latido de la 10.G1). Métrica `genaipocs.messaging.settle_failures`, por suscripción y operación.
- **Mirar**: qué operación domina. Con `modack`, los turnos superan el plazo y el latido llega tarde (`PUBSUB__MAX_LEASE_S`, `ack_deadline_seconds` de la suscripción). Con `ack`, el plazo ya había caducado o la red falla. En Pub/Sub, `expired_ack_deadlines_count` de la suscripción.
- **Mitigar**: el mensaje vuelve y la idempotencia del CaseStore evita el doble efecto, pero el modelo se paga otra vez. Subir el plazo o bajar el lote (`max_messages`) si los turnos son largos; revisar la red si son errores transitorios.

<a id="backlog-colas"></a>
### `PubSubBacklogGrowing` y `PubSubAckDeadlinesExpiring` · cola de Pub/Sub (solo GCP)

- **Qué mide**: más de 100 mensajes sin confirmar en una suscripción `.worker` durante 10 min (la misma consulta que usan el autoescalador y CREMA, `pubsub_backlog_promql`); o plazos de ack vencidos de forma sostenida (`expired_ack_deadlines_count`).
- **Mirar**: réplicas del worker pool frente al objetivo de CREMA (10.G4); errores del worker; si la cola es `case.outcomes`, sus consumidores (notificaciones, Workflows).
- **Mitigar**: subir el máximo de réplicas o el objetivo de backlog por réplica; si los workers fallan, el mensaje acaba en la DLQ tras `max_deliveries` (revisarla antes de reintentar).

<a id="ingesta-logs"></a>
### `LogIngestionPace` · los logs van camino de salir del tramo gratuito (solo GCP)

- **Qué mide**: GiB ingeridos en Cloud Logging en la última hora, proyectados a un día, por encima del ritmo que agota los 50 GiB gratis al mes.
- **Mirar**: en *Logs Storage*, qué recurso y qué `log_id` crecen; si alguien dejó `TELEMETRY__LOG_LEVEL=DEBUG` (lo excluye `observability.tf`) o un bucle de errores.
- **Mitigar**: añadir una exclusión en `observability.tf` (no hay tope diario como en Log Analytics: GCP solo deja filtrar), bajar el nivel de log o el muestreo.

<a id="faithfulness"></a>
### `FaithfulnessDrop` · las respuestas se apoyan menos en las fuentes

- **Qué mide**: faithfulness media de la última hora por debajo de 0,8 en la evaluación online (LLM-juez sobre una muestra), con al menos 20 muestras.
- **Mirar**: en Langfuse, filtrar por la puntuación `online-faithfulness` baja y abrir las trazas; comparar con el último cambio de prompt, índice o modelo.
- **Causas típicas**: reindexado con otro chunking, un prompt nuevo que invita a completar con conocimiento propio, un modelo distinto tras un cambio de router.
- **Mitigar**: volver a la versión anterior del prompt o del índice; pasar el caso al gate offline (fase 5) antes de volver a desplegar.

<a id="inyeccion"></a>
### `PromptInjectionSpike` · intentos de inyección

- **Qué mide**: bloqueos del harness por `prompt_injection` o `indirect_injection` por encima de 0,05/s durante 10 min.
- **Mirar**: `genaipocs.guardrail.triggers` por código; en Jaeger, turnos con `genaipocs.agent.guardrails` y su `genaipocs.caller.plan`.
- **Mitigar**: el harness ya bloquea. Si viene de un usuario o de un partner concreto (descripciones de eventos), limitarlo y avisar a Seguridad; si es una campaña, endurecer el rate limit del plan anónimo.

<a id="drift"></a>
### `DistributionDrift` · la mezcla de hoy no se parece a la de la semana

- **Qué mide**: PSI entre el último día y los 7 anteriores por encima de 0,25, durante 1 h y con muestra mínima (200 casos o tools; 50 veredictos del juez). Señales (`domain/drift.py`): `case-intents` (intenciones del triaje), `agent-tools` (tools ejecutadas) y `agent-resolution` (resolución según el juez online). Entre 0,1 y 0,25 no alerta, pero se ve en el panel «Drift» del dashboard.
- **Mirar**: qué categoría se mueve (`sum by (genaipocs_case_intent)(increase(genaipocs_cases_triaged_total[1d]))` frente a la semana); si coincide con un despliegue (prompt, modelo, router) o con algo de fuera (una ola de cancelaciones, una campaña, un partner nuevo).
- **Interpretar**: el drift **no es un error**, es una pregunta. Si cambian las intenciones y no la resolución, el sistema aguanta el cambio; si cambia la resolución o las tools sin cambiar las intenciones, algo se ha roto por dentro (modelo del proveedor, prompt, índice).
- **Mitigar**: si es interno, volver a la versión anterior del prompt o del modelo (fase 12.6) y pasar el gate offline. Si es externo y dura, ampliar los datasets de evals con los casos nuevos (`evals/datasets/`) y recalibrar el juez: la referencia de "normal" ha cambiado.

<a id="cambio-proveedor"></a>
### Cambio de comportamiento de un proveedor · el servicio gestionado cambia solo

Sin alerta propia: se detecta con un conjunto de regresión o porque sube un falso positivo (fase
S.2, el caso de Prompt Shields: de 0/12 a 1/12 falsos positivos entre octubre y diciembre de 2026,
sin cambios en el repo).

- **Mirar**: la página de novedades del servicio y repetir su conjunto etiquetado (`uv run python -m rag_evals.shields --shield azure|bedrock|gcp`, `evals/datasets/shield-cases-v1.jsonl`; para modelos, los gates de evals).
- **Mitigar**: si el cambio rompe un flujo legítimo, combinar o desactivar el escudo gestionado y quedarse con el del harness (cierra ante fallo; ver fase 8), o pasar a otro proveedor con el gateway (`LLM_GATEWAY__FALLBACK_PROVIDERS`).
- **Cerrar**: anotar el antes y el después con fecha en el doc de la fase y, en una entidad financiera, registrarlo como incidente del proveedor (DORA, art. 30.3.b: aviso previo de cambios).

<a id="notificacion-reguladores"></a>
## Notificación a reguladores (si Genaipocs fuera una entidad financiera)

Añadido en la fase S.2 ([mapa completo](fase-s-seguridad.md#s2--si-genaipocs-fuera-una-entidad-financiera)).
Un mismo incidente puede activar tres relojes a la vez; cada uno empieza en un momento distinto.
No es asesoría legal: el responsable de cumplimiento decide si se notifica.

| Norma | Cuándo aplica | Plazo | A quién |
|---|---|---|---|
| DORA (Reglamento Delegado 2025/301) | Incidente TIC clasificado como grave | Inicial: 4 h desde la clasificación y 24 h como mucho desde que se conoce · intermedia: 72 h · final: 1 mes | Autoridad financiera competente |
| RGPD (art. 33) | Brecha de datos personales con riesgo para las personas | 72 h desde que se conoce | Autoridad de protección de datos (en España, la AEPD) |
| AI Act (art. 73) | Incidente grave de un sistema de alto riesgo (solo con un caso del anexo III, como el scoring) | 15 días; 2 si es generalizado o afecta a infraestructura crítica; 10 si hay una muerte | Autoridad de vigilancia del mercado |

**Cuándo un incidente TIC es grave según DORA** (Reglamento Delegado 2024/1772, art. 8): afecta a
servicios críticos **y** hay un acceso malicioso con posible pérdida de datos, **o** se superan dos
umbrales de esta tabla.

| Criterio | Umbral |
|---|---|
| Clientes afectados | > 10 % de los del servicio o > 100 000 |
| Duración | > 24 h, o > 2 h caído un servicio que sostiene funciones críticas |
| Extensión geográfica | 2 o más Estados miembros |
| Pérdida de datos | Afecta a la disponibilidad, autenticidad, integridad o confidencialidad |
| Impacto económico | > 100 000 € |
| Recurrencia | 2 o más incidentes en 6 meses con la misma causa raíz |

Ejemplos con el asistente de Genaipocs (300 M de usuarios):

- **El proveedor de modelos cae 3 h.** El asistente degrada a citas literales (fase 10), así que el
  servicio no llega a caerse y no se pierden datos. Como mucho se cruza el umbral de clientes, así
  que no es grave para DORA. El fallback del gateway, si está activo, acorta el incidente.
- **La PII de los hilos llega a un tercero.** Se cumplen la pérdida de datos y el umbral de clientes
  (más de 100 000), así que es grave para DORA si el servicio es crítico. Además es una brecha del
  RGPD: dos relojes a la vez, 4/24 h y 72 h.
