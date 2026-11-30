---
applyTo: "services/booking_agent/**,packages/genaipocs_core/src/genaipocs_core/application/agents/**,packages/genaipocs_core/src/genaipocs_core/domain/preferences.py,packages/genaipocs_core/src/genaipocs_core/adapters/agentcore_memory.py,packages/genaipocs_core/src/genaipocs_core/adapters/memory_bank.py,packages/genaipocs_core/src/genaipocs_core/adapters/foundry_memory.py,packages/genaipocs_core/src/genaipocs_core/adapters/memory_factory.py,packages/genaipocs_core/src/genaipocs_core/adapters/thread_document.py,scripts/provision_foundry_agent.py,scripts/provision_foundry_memory.py"
description: "Agente en 7 sabores, context engineering y carril A (fase 7)."
---

# Booking agent (fase 7)

Doc: `docs/fase-7-agentes.md`.

## Contratos comunes (no romperlos)

- `AgentSpec` único (`spec.py`): prompt, tools de ticketing + `search_knowledge` + `load_skill` + `remember_preference`, skills en `booking_agent/skills/*/SKILL.md`, `ContextPolicy`, `fallback_answer`.
- `AgentRuntime.respond(thread_id, message, ToolContext) -> AgentTurn` (en `genaipocs_core/application/agents/runtime.py`).
- Todas las tools pasan por `JournaledExecutor` (lock de escrituras + diario), envuelto por `GuardedExecutor` del harness. El modelo, por `LLMPort` (los frameworks usan un puente al gateway, `booking_agent/bridges/`).
- Identidad fuera del modelo en cada sabor (contexto/`invocation_state`/`function_invocation_kwargs`); el dueño del hilo se comprueba antes de invocar.
- Un sabor nuevo se registra en `FLAVORS` y debe pasar la suite genérica y `rag_evals.agents` / `rag_evals.attacks` sin tocar el resto. `MANAGED_FLAVORS` quedan fuera de los tests genéricos.

## Sabores (`booking_agent/flavors/`)

- `native` (`ToolLoop`) · `langgraph` (`StateGraph` prepare→agent⇄tools→fallback, `InMemorySaver`, `context_schema=ToolContext`) · `llamaindex` (`FunctionAgent`, `streaming=False`, `max_iterations` = N + 1) · `maf` (`Agent` + `GatewayChatClient` por capas, `HistoryProvider` sobre `CheckpointStore`) · `strands` (`GatewayModel` Converse con `cachePoint`, `JournaledTool`, `NullConversationManager`; amplía la lista `messages` en sitio) · `adk` (7.G2: `LlmAgent` + `Runner` con una sesión de `InMemorySessionService` sembrada por turno desde el `CheckpointStore`; `GatewayLlm` envía nuestro prefijo en lugar del `system_instruction` de ADK; instrucción como función, sin plantillas `{estado}`; identidad en la *closure* de `JournaledTool`, nunca en `session.state`; límite con `IterationLimit` (`before_model_callback`), no `max_llm_calls`, que ADK registra como error).
- Puentes (`booking_agent/bridges/`): `GatewayChatModel` (`BaseChatModel` de LangChain; `bind_tools` traduce formato OpenAI → `ToolSpec` con `strict`) y `GatewayFunctionLLM` (`FunctionCallingLLM` de LlamaIndex; `tool_calls`/`cache_checkpoint` en `additional_kwargs`).
- JSON inválido del modelo viaja crudo hasta el ejecutor (en MAF y Strands, envuelto en `__raw_arguments__`) para que el error tipado vuelva al modelo.
- *Thought signatures* de Gemini (`ToolCall.signature`, 7.G1): todo puente las conserva de ida y vuelta (Strands `toolUse.reasoningSignature`; LangChain `additional_kwargs["tool_call_signatures"]`; LlamaIndex `tool_calls[].signature`; MAF `additional_properties["signature"]`). Al compactar, el historial conservado va sin firmas (`without_signatures`; en LangGraph se sustituye cada mensaje en el estado del grafo). Un sabor nuevo entra en `evals/tests/test_agent_signatures.py`.

## Context engineering (`genaipocs_core/application/agents/`)

- `build_prompt`/`build_prompt_prefix`: prefijo estable → contexto de sesión → historial → mensaje (maximiza el cache hit).
- Compactación por intercambios con histéresis + resumen; hilos con dueño y concurrencia optimista; preferencias de lista cerrada (`domain/preferences.py`).

## Carril A (`booking_agent/managed/`)

- `foundry`: function tools ejecutadas en el cliente, historial en una `conversation` del servicio; `LocalAgentService` emula el servicio en local (`create`); el servicio real se usa con `create_cloud` / `booking_agent --flavor foundry --foundry-service`. `scripts/provision_foundry_agent.py [--apply]` (dry-run por defecto): volver a publicar tras cambiar el prompt o las tools.
- Suite en modo `llm`: se evalúa el resultado (escrituras esperadas, estado, invariantes, contenido); la trayectoria exacta, las skills y los errores guionizados solo en `scripted`, y los escenarios `harness` no corren con modelo real.
- `agentcore`: contrato `POST /invocations` + `GET /ping` (`create_runtime_app(sabor)`), identidad = `runtimeUserId`, sesión = `runtime_session_id(cliente, hilo)` (sha256, ≥ 33 chars). Memoria en `adapters/agentcore_memory.py`. Terraform `aws/agentcore.tf` desactivado por defecto.
- `agentplatform` (7.G3): contrato de Agent Runtime `POST /api/reasoning_engine` (`{"class_method": "query", "input": {user_id, session_id, message}}` → `{"output": ...}`) + `GET /`, alojando `adk`; el error de hilo ajeno va dentro de `output`. `create` = emulador en proceso que **avisa** una vez por proceso; `create_cloud(build_agent_runtime_client(settings))` = `reasoningEngines.query` real. Memoria en `adapters/memory_bank.py` (Sessions: un evento por guardado con la instantánea en `state_delta`; Memory Bank: escritura directa `clave=valor`), instantánea compartida en `adapters/thread_document.py`. `GCP_AGENT_PLATFORM__MEMORY_ENGINE` / `RUNTIME_ENGINE` vacías = local. Terraform `gcp/agent_platform.tf` (7.G4, desactivado): motor *standalone* de memoria y Runtime con `AGENT_IDENTITY`; su `spec.class_methods` se lee de `contracts/agent_runtime.json`, generado desde `QueryInput` (`python -m booking_agent.managed.agent_runtime --update`; un test lo comprueba).

- `agentcore_harness` (7.P3): AgentCore harness con *inline functions* (`managed/agentcore_harness.py`). `harness_definition` (= `CreateHarness`) desde el `AgentSpec` con `allowedTools` solo `@<tool>` (sin la lista, el modelo tendría `shell` y ficheros) y memoria del harness desactivada; historial en la sesión (`runtime_session_id(cliente, hilo)`), cada invocación manda solo lo nuevo (`user_text` o `tool_results`); contexto de sesión como segundo bloque de `systemPrompt`. `parse_stream` lee el último mensaje (texto, inline calls troceadas, `stopReason`, uso) y lanza `HarnessError` con eventos de error. Al cortar en `max_iterations` el hilo **rota de sesión** (una llamada pendiente bloquea la sesión). `LocalHarness` = emulador (`create`); `create_cloud(BotoHarnessClient)` con `AGENTCORE__HARNESS_ARN` (`--agentcore-harness-service`). Hueco conocido como `foundry`: `memory-summary-long-thread-es` (sin compactación propia). No se llama `harness`: choca con el harness de la fase 8. Terraform `aws/agentcore_harness.tf` (7.P4, desactivado) lee `contracts/agentcore_harness.json`, generado desde el `AgentSpec` (`python -m booking_agent.flavors.agentcore_harness --update`; un test lo comprueba): tras cambiar prompt o tools, regenerarlo.

## Memoria gestionada (pasada 7.P)

- `open_agent_memory(settings)` (`adapters/memory_factory.py`) elige hilos y preferencias con `AGENT_MEMORY__BACKEND` = `memory` (por defecto) · `agentcore` (`AGENTCORE__MEMORY_ID`) · `agentplatform` (`GCP_AGENT_PLATFORM__MEMORY_ENGINE`) · `foundry` (preferencias en la memoria de Foundry; hilos en el proceso). Falla al arrancar si falta el recurso; los contenedores de `agentcore.tf` y `agent_platform.tf` fijan su backend.
- Memoria de Foundry (`adapters/foundry_memory.py`, preview): `beta.memory_stores` de `azure-ai-projects` (`>=2.4,<2.5`: desde la 2.5 exige openai 3). Escritura directa (`create_memory`/`update_memory`/`delete_memory`), nunca `update_memories` (extracción por LLM); una memoria `user_profile` por clave con `clave=valor` (`domain/preferences.py`, compartido con Memory Bank) y `scope` = cliente. El `Protocol` declara `Awaitable` (no `async def`): `test_foundry_memory.py` lo comprueba con mypy contra el SDK.
- Almacén: `scripts/provision_foundry_memory.py [--apply] [--forget CLIENTE]` (dry-run por defecto; `sync_memory_store` crea solo con `404` y, si existe, lista la deriva sin recrearlo: las opciones solo se fijan al crear). Terraform `foundry_memory_enabled` da *Cognitive Services OpenAI User* a la identidad del proyecto (`count` solo con variables).

## CLI (con coste)

- `uv run python -m booking_agent --flavor native --customer cus_... ["pregunta"]` (usa el harness por defecto).
