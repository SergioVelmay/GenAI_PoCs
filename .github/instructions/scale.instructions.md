---
applyTo: "services/edge_api/**,packages/genaipocs_core/src/genaipocs_core/application/admission.py,packages/genaipocs_core/src/genaipocs_core/domain/admission.py,packages/genaipocs_core/src/genaipocs_core/ports/rate_limit.py,packages/genaipocs_core/src/genaipocs_core/adapters/redis_*.py,packages/genaipocs_core/src/genaipocs_core/application/llm/resilience.py,packages/genaipocs_core/src/genaipocs_core/domain/semantic_cache.py,packages/genaipocs_core/src/genaipocs_core/application/semantic_cache.py,packages/genaipocs_core/src/genaipocs_core/ports/semantic_cache.py,evals/src/rag_evals/semantic_cache.py,packages/genaipocs_core/src/genaipocs_core/application/llm/streaming.py,packages/genaipocs_core/src/genaipocs_core/application/answer_stream.py,packages/genaipocs_core/src/genaipocs_core/domain/autoscaling.py,packages/genaipocs_core/src/genaipocs_core/application/autoscaler.py,packages/genaipocs_core/src/genaipocs_core/ports/scaling.py,packages/genaipocs_core/src/genaipocs_core/adapters/queue_metrics.py,packages/genaipocs_core/src/genaipocs_core/adapters/compose_scaler.py,scripts/queue_autoscaler.py,scripts/capacity_plan.py,services/orchestrator/src/orchestrator/load_worker.py,packages/genaipocs_core/src/genaipocs_core/adapters/simulated_llm.py,loadtests/**,scripts/load_report.py,evals/reports/load/**"
description: "Escala: edge, admisión, rate limiting distribuido y resiliencia del cliente LLM (fase 10)."
---

# Escala y patrones asíncronos bajo carga (fase 10)

## Principios

- **Nada espera sin límite.** Toda cola o espera tiene máximo (`max_wait`, `capacity`, `time_budget`); si no cabe, se rechaza con `Retry-After` (429 por usuario, 503 por saturación, 504 por presupuesto agotado). Una cola infinita solo convierte la sobrecarga en timeouts.
- **Decidir pronto y barato**, de lo más barato a lo más caro: validación (422) → identidad (401) → *load shedding* por prioridad en memoria (503) → rate limit por usuario en Redis (429) → modelo.
- La identidad y el plan salen de un **token firmado** (`sub` y claim `plan`), nunca de una cabecera del cliente. Token inválido = 401, no anónimo. Plan desconocido = `public`.
- Prioridad por plan (dominio, `CAPACITY_SHARE`): internos 100 % de la capacidad, públicos 80 %, anónimos 60 %.
- Estado de límites compartido entre réplicas en **Redis** (`RedisRateLimiter`, GCRA en Lua atómico, reloj de Redis, hash tag `{genaipocs-rl}`). El de memoria (`InMemoryRateLimiter`) tiene la misma semántica: tests y plan B.
- Si Redis cae: **fail-open** con límite local por réplica (edge) o con el `RateLimitedLLM` local (modelo). El adaptador no reintenta (`Retry(NoBackoff(), 0)`) y se enfría `cooldown_seconds`.

## Caché semántica (10.3)

- La similitud solo **propone** candidatos; el dominio (`domain/semantic_cache.py`) exige además las mismas **facetas** (ciudades con alias, categorías, operación —reembolso, cambio de fecha, cesión—, IDs `evt_`/`ven_` y números). Sin guarda, la misma pregunta sobre otra ciudad es un falso acierto.
- **Espacio** (`CacheScope.key()`): ACL del plan + idioma + `index_version` + modo. Subir `SEMANTIC_CACHE__INDEX_VERSION` invalida todo sin recorrer claves.
- **Nunca** se busca, guarda ni fusiona lo personal (`ord_`, `cus_`, emails, "mi pedido", "my order"...). Solo se guardan respuestas con citas (no abstenciones).
- El umbral depende del modelo de embeddings: `CALIBRATED_THRESHOLDS` (hashing 0,55). Un modelo sin calibrar no activa la caché. Calibrar: `uv run python -m rag_evals.semantic_cache [--embeddings azure|bedrock|gcp --budget-eur 0.01]`; la CI ejecuta `--check` (0 falsos aciertos con guarda en todo el barrido, 0 personales guardadas, tasa mínima de aciertos).
- Si el almacén cae, la caché se salta (`unavailable`), nunca tumba la petición. Un acierto sigue contando para el rate limit del usuario.
- En el edge, `CachedAssistant` fusiona preguntas idénticas en curso (*single-flight*, por réplica) y expone `X-Cache: HIT|MISS|COALESCED|BYPASS`.
- Redis: índice `idx:<prefijo>:<dimensiones>` (HNSW, coseno) sobre hashes `genaipocs-sc:<dim>:<id>` con `EXPIRE`. El campo de la respuesta se llama `answer` (`payload` choca con `Document` de redis-py).
- **Portable a Valkey** (10.G2, Memorystore for Valkey y ElastiCache): el índice solo declara `scope` (TAG) y `embedding` (VECTOR); nada de `TEXT`, `SORTBY` ni `AS` en el KNN (la distancia sale de `__embedding_score` y se ordena en el adaptador); el prefijo **sin hash tag** (Valkey rechaza `{...}` en el `PREFIX`; las llaves de un prefijo antiguo se quitan); `FT.DROPINDEX` sin `DD`. El cliente compartido (`adapters/redis_client.py`, `scale_redis_client`) fuerza **RESP2**: con RESP3, Valkey contesta a `FT.SEARCH` con un array y el parser de redis-py espera un mapa. Los tests de integración del rate limiter y de la caché se repiten contra Redis 8 (`:6380`) y `valkey-scale` (`valkey/valkey-bundle:9.0.8`, `:6381`), en local y en la CI.
- Memorystore: `SCALE_REDIS__AUTH=gcp_iam` (token de acceso de Google como contraseña, pedido en cada conexión nueva; `roles/memorystore.dbConnectionUser`) y `SCALE_REDIS__TLS=true` + `SCALE_REDIS__TLS_CA_FILE`. Terraform en `infra/terraform/gcp/memorystore.tf` (`memorystore_enabled`, salida `scale_redis_env`).

## Streaming (10.4)

- `StreamingLLMPort.stream()` (solo texto, sin tools ni salida estructurada): `TextDelta`… y al final un `LLMResponse` con el uso. Adaptadores: Azure (`stream=True` + `include_usage`), Bedrock `ConverseStream` (hilo lector + cola) y `FakeLLM` (palabra a palabra). Quien no lo implemente se adapta con `stream_from` (un trozo).
- Todas las capas del gateway lo respetan: cuota reservada igual que sin streaming, hueco del bulkhead ocupado **todo** el stream, breaker que cuenta fallos a mitad, coste al llegar la respuesta final y traza fallida si el cliente corta. `FallbackLLM` solo reintenta o salta **antes del primer trozo**: después no se empalman respuestas.
- Presupuesto en streams con `with_deadline` (no `time_budget`: un stream HTTP empieza en una tarea y sigue en otra, y un `ContextVar` no cruza).
- Edge: `POST /ask/stream` (SSE: `delta`, `done` con `verified` y `cache`, `error`, latido `: ping`). Se espera al primer evento antes de responder (*priming*): lo anterior es un código HTTP (429/503/504); lo posterior, `event: error`. El hueco de admisión se libera con un `AsyncExitStack` al terminar o si el cliente se va.
- Modo `generative` (`StreamingAnswerer`): citas `[n]` verificadas al final; sin citas válidas, `verified=false` y no se cachea. Lo que no admite error (importes, reembolsos) no se hace en streaming.

## Casos: 202, idempotencia y outbox (10.5)

- El dueño de un caso es el cliente del token, en `EDGE__CUSTOMER_CLAIM` (`sub` por defecto; en la nube, un claim que solo escriba el administrador, como `custom:customer_id` en Cognito; con Entra, `oid` y `EDGE__IDENTITY_LINKS`, como en el gateway MCP). La cuota sigue yendo por `sub`. Un token válido sin ese claim puede preguntar, pero `POST /cases` le da 403.
- `POST /cases` exige identidad (401) e `Idempotency-Key` (400 sin ella, 422 mal formada). Misma clave y cuerpo ⇒ mismo caso (`Idempotent-Replayed: true`); otro cuerpo ⇒ 409. La clave es por cliente.
- El alta (`case_submissions`) y el evento `support.emails` van en una transacción (outbox); los workers y el relay hacen el resto. `GET /cases/{id}` y `/cases/{id}/events` (SSE `status`, `retry:`, `timeout` al vencer `EDGE__CASE_STREAM_SECONDS`) solo para el dueño o personal interno (404 si no es suyo).
- Base de datos caída ⇒ 503 + `Retry-After` (manejadores de `OSError` y `DBAPIError`), nunca 500. `EDGE__CASES_BACKEND=postgres|memory|disabled`.

## Autoescalado por cola (10.6)

- Regla pura en `domain/autoscaling.py` (la de KEDA `queueLength`): `ceil(mensajes / objetivo)` entre mínimo y máximo, activación desde 0, subida limitada por paso (+N o el doble), bajada al máximo pedido en la ventana de estabilización y a 0 solo tras el enfriamiento. Se escala por la cola (listos + sin confirmar), no por CPU: un worker de LLM espera al modelo.
- `CapacityPlan` (ley de Little + cuota TPM): el `max_replicas` sensato es el techo de la cuota (`max_useful_replicas`); por encima solo hay 429. `uv run python scripts/capacity_plan.py`.
- Controlador `application/autoscaler.py` (`QueueAutoscaler`): dry-run por defecto; si no puede leer la cola, no toca nada. Métricas: `RabbitMQManagementMetrics` (API de gestión, puerto 15672), `SqsQueueMetrics` y `PubSubBacklogMetrics` (10.G1: Cloud Monitoring con PromQL, `pubsub_backlog_promql()` es la fuente única de la consulta; 1-3 min de retraso; sin muestra = `QueueUnavailableError` salvo `value_if_null`; el emulador no tiene métricas; `queue_autoscaler.py --broker pubsub`); actuador `DockerComposeScaler` (`up -d --no-recreate --scale`, cuenta las réplicas que existen, como `spec.replicas`).
- Demo sin coste: `queue-worker` (perfil `scale`, 0 réplicas, `orchestrator.load_worker`) + `scripts/queue_autoscaler.py --apply` + `python -m orchestrator.load_worker --publish N`. Informe en `evals/reports/autoscaling.md`.
- Nube (Terraform, `queue_workers_enabled=false`): Container Apps con regla KEDA `azure-servicebus` e identidad (`queue_workers.tf` de Azure: workers de triaje y de casos, cada uno con su relay del outbox, y especialistas A2A internos; permisos de PostgreSQL por papel con `scripts/grant_postgres_principal.py --profile triage|cases|specialist`) y ECS Fargate con *target tracking* sobre mensajes por tarea (`queue_workers.tf` de AWS). GCP (10.G4): worker pool de Cloud Run en `MANUAL` (`ignore_changes` sobre las instancias) escalado por **CREMA** (KEDA como servicio de Cloud Run, configuración en Parameter Manager) con el escalador `prometheus` y la **misma PromQL** que `pubsub_backlog_promql()` (un test de Python lo comprueba); y `edge_armor.tf`: edge en Cloud Run solo accesible por un ALB externo con Cloud Armor (baneo por IP, tope por IP sin token y por token), capa gruesa delante del GCRA fino del edge.

## Pruebas de carga (10.7)

- Contra el **proveedor simulado** (`LLM_PROVIDER=simulated`, `SimulatedLLM`): latencia (TTFT + tokens/s), cuota TPM/RPM compartida en Redis (429 con `retry_after`) y 5xx opcionales. Coste 0; nunca carga contra un modelo real sin presupuesto acordado.
- Locust (grupo `load`, no lo instala la CI): `loadtests/locustfile.py` con la forma `FestivalOnSale` (`LOAD_PEAK`, 200 por defecto) y usuarios Visitor (SSE, mide TTFT), Anonymous, Staff, CaseSubmitter (doble clic) y Abuser. El edge se arranca con `loadtests/run_edge.ps1 -Profile protegido|sin_cache|ingenuo` (sin el `.env`).
- Informe: `scripts/load_report.py <prefijos> --out evals/reports/load/README.md`. Se versionan `_stats.csv`, `_failures.csv`, `_ready.json` y el informe; no el histórico ni el HTML.
- **Un bulkhead por ruta**: `/cases` tiene su compartimento (`EDGE__CASES_CAPACITY`, `AdmissionController.bulkhead()`) con el mismo rate limit por usuario.
- **Degradación**: con el modelo saturado antes del primer trozo, `RagAssistant` responde en modo extractivo con `degraded=true` (no se cachea). `EDGE__DEGRADE_ON_SATURATION`. En el edge, `LLM_GATEWAY__MAX_QUEUE_SECONDS` corto (2 s): lo interactivo no espera cuota 10 s.
- La carga y el edge en la misma máquina comparten CPU (Locust avisa): las colas largas de p99 en local son en parte del generador. Para cifras finales, Azure Load Testing con el mismo locustfile; en GCP (10.G5), sin servicio gestionado, un Cloud Run job con la imagen de `loadtests/Dockerfile` (Locust del lock + `edge_api`, `--processes -1` en 8 vCPU: el modo distribuido no funciona sin red entre instancias), CSV en Cloud Storage y clave de firma de los tokens de prueba desde Secret Manager (`infra/terraform/gcp/load_test.tf`).

## Edge (`services/edge_api`)

```powershell
docker compose --profile scale up -d                       # Redis 8 en :6380 y Valkey en :6381
$env:RATE_LIMIT__BACKEND = "redis"
uv run uvicorn edge_api.app:create_app --factory --port 8200
uv run python -m edge_api.tokens --user ops-ana --plan internal   # token de desarrollo
```

- `create_app(edge, settings=..., assistant=..., controller=..., resolver=...)`: todo inyectable; los tests usan `FakeAssistant`, `InMemoryRateLimiter` y claves RSA generadas.
- `/health` (liveness) y `/ready` (readiness: 503 con la réplica llena, más contadores).
- El asistente es un puerto (`Assistant`); en local, `RagAssistant` sobre el `RetrievalService` en proceso. El ACL lo decide el plan (`access_scope`).
- Variables: `EDGE__*`, `RATE_LIMIT__*`, `SCALE_REDIS__*` (`.env.example`).

## Tests

- Unitarios deterministas con reloj falso (`FakeTime`) y sin Redis.
- Integración (`-m integration`): `RedisRateLimiter` contra Redis real (concurrencia entre réplicas, paridad con GCRA, TTL, fallo rápido). En la CI, Redis sin contraseña (los *services* no admiten `command`).
