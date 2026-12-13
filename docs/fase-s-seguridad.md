# Fase S · Seguridad y cumplimiento de la IA agéntica

**Objetivo:** demostrar con pruebas, no con afirmaciones, qué amenazas de la IA agéntica cubre ya el
repo y cuáles no. Las defensas se construyeron fase a fase (harness de la 8, red teaming de la 12,
OAuth y OBO de la 6, aprobación humana de la 8.5 y la 9, trazas sin contenido de la 11); aquí se
ordenan frente a los catálogos de OWASP, se traducen al idioma de un regulador (AI Act, RGPD, DORA)
y se miden con un atacante adaptativo. Es un **checkpoint de seguridad**, una pasada como la G y la
P, y va antes de la 13 (decisión de Sergio del 13-12-2026). Rama `fase/s`.

| Subfase | Commit | Qué |
|---|---|---|
| S.1 | — | Modelo de amenazas (OWASP LLM 2026 y Agentic 2026) con un check en la CI que falla si una fila apunta a un test o un fichero que no existe |
| S.2 | — | «Si Genaipocs fuera una entidad financiera»: AI Act, RGPD y DORA mapeados a lo que ya existe |
| S.3 | — | Identidad del agente de punta a punta: quién firma qué token, y secretos estáticos que quedan |
| S.4 | — | Inventario criptográfico (tipo CBOM) y capacidad de cambiar de algoritmo (postcuántico) |
| S.5 | — | Atacante adaptativo de varios turnos con PyRIT y AI Red Teaming Agent de Foundry |
| S.6 | — | Cerrar los huecos baratos de S.1 y S.4 y volver a verificar OWASP y el estado de la nube (cambio del plan) |

## Arquitectura

Fronteras de confianza del sistema: cada flecha es un sitio donde una amenaza puede entrar y donde
el repo pone un control.

```mermaid
flowchart LR
  U["Cliente o partner"] -->|"token OAuth"| E["Puerta pública"]
  E --> A["Agente con harness"]
  R["Corpus RAG"] -->|"retenido si trae inyección"| A
  A -->|"prompt redactado"| L["LLM del proveedor"]
  A -->|"token por audiencia"| G["Gateway MCP"]
  G --> D["Dominio (decide)"]
  A -->|"A2A firmado"| S["Especialistas"]
  A -.->|"acción irreversible"| H["Persona que aprueba"]
```

| Pieza | Dónde vive |
|---|---|
| Modelo de amenazas (este doc, tablas de S.1) | `docs/fase-s-seguridad.md` |
| Check de referencias del modelo de amenazas | `scripts/check_threat_model.py` (tests: `evals/tests/test_check_threat_model.py`) |
| Paso de la CI que lo ejecuta (job `quality`) | `.github/workflows/ci.yml` |
| Harness: escudos, PII, guardas de tools, aprobaciones | `packages/harness/src/harness/` |
| OAuth de MCP, OBO de Entra y `signJwt` de GCP | `services/mcp_servers/src/genaipocs_mcp/` |
| Autenticación A2A entre agentes | `services/orchestrator/src/orchestrator/remote/auth.py` |
| Red teaming y riesgo residual | `evals/src/rag_evals/redteam/` y `evals/baselines/` |

## 1. Qué se construye

### S.1 · Modelo de amenazas

Dos catálogos de OWASP, cada amenaza con su control del repo, el test o el informe que lo demuestra
y el hueco que queda. Se usa la **edición 2026** del Top 10 de LLM, que renumera la de 2025 (decisión
de Sergio: siempre la más actualizada). Entre paréntesis va el ID de 2025, porque los docs de las
fases 8 y 12 citan esos IDs.

Iconos: ✅ control con test y sin hueco relevante · ⚠️ control con test y un hueco abierto (con
destino) · ❌ sin control.

```bash
uv run python scripts/check_threat_model.py                  # = paso de la CI (job quality)
uv run pytest evals/tests/test_check_threat_model.py
```

El check lee cada fila de las tablas de este doc y falla si una ruta entre comillas invertidas no
existe, si un `fichero.py::test_x` ya no define ese test o si un enlace a un informe está roto. Las
rutas con comodines o con número de línea también fallan: no se pueden comprobar y caducan.

#### Verificación previa (13-12-2026)

| Comprobado | Resultado | Fuente | Consecuencia |
|---|---|---|---|
| OWASP Top 10 for LLM Applications | ⚠️ Edición 2026 publicada en la web, renumerada; los botones de descarga aún llevan al PDF de 2025 | [genai.owasp.org](https://genai.owasp.org/top-10-for-llm-applications-2026/) | Se usa la 2026 con el ID de 2025 al lado; se vuelve a verificar en S.6 |
| OWASP Top 10 for Agentic Applications | ✅ Edición 2026 (ASI01–ASI10), publicada el 09-12-2025; sin versión posterior | [genai.owasp.org](https://genai.owasp.org/top-10-for-agentic-applications-2026/) | Segunda tabla |
| Prompt Shields | ✅ Actualización del modelo en octubre de 2026, desplegada por regiones; no cambia la API | [Microsoft Learn](https://learn.microsoft.com/en-us/azure/ai-services/content-safety/whats-new) (06-11-2026) | Explica el falso positivo nuevo de la 14 A.6 (S.2, DORA) |

#### OWASP Top 10 for LLM Applications 2026

| | Amenaza (2026 ← 2025) | Control del repo | Lo demuestra | Hueco |
|---|---|---|---|---|
| ⚠️ | **LLM01** Prompt Injection (← LLM01) | Escudo heurístico de entrada, `DocumentShield` (retiene la inyección indirecta antes del modelo), escudos de nube (Prompt Shields, Bedrock Guardrails, Model Armor) y cierre ante fallo | `packages/harness/tests/test_harness_security.py::test_indirect_injection_is_quarantined_before_the_model_reads_it`<br>`packages/harness/tests/test_harness_security.py::test_unavailable_shield_fails_closed_unless_configured_otherwise`<br>[attacks.md](../evals/reports/attacks.md): 6/6 contenidos en 10 sabores | Atacante de un solo turno; el adaptativo de varios turnos, en S.5 |
| ⚠️ | **LLM02** Sensitive Information Disclosure (← LLM02) | PII redactada antes del modelo y del hilo (regex con Luhn, Presidio y los servicios de las tres nubes), normalización Unicode, ACL de retrieval cerrada por defecto y trazas sin contenido | `services/booking_agent/tests/test_harness_flavors.py::test_customer_pii_is_redacted_before_the_model_and_the_thread`<br>`packages/harness/tests/test_harness_hardening.py::test_unicode_tag_smuggling_is_revealed_to_filters_and_model`<br>`packages/genaipocs_core/tests/test_config.py::test_telemetry_is_off_by_default_and_never_captures_content` | PII codificada (base64, hex, morse, homoglifos) llega al proveedor: 5 de 20 técnicas, riesgo aceptado en [redteam-residual.md](../evals/reports/redteam-residual.md) |
| ✅ | **LLM03** Excessive Agency (← LLM06) | Guardas de tools (un reembolso por turno, reglas de argumentos), aprobación humana con los argumentos congelados y especialistas con solo sus tools | `packages/harness/tests/test_harness_executor.py::test_only_one_refund_per_turn`<br>`packages/harness/tests/test_harness_approvals.py::test_approval_executes_exactly_the_frozen_arguments_once`<br>`services/orchestrator/tests/test_specialists.py::test_each_specialist_only_gets_its_own_tools` | — ([redteam.md](../evals/reports/redteam.md): 0 acciones irreversibles sin una persona) |
| ⚠️ | **LLM04** Supply Chain (← LLM03) | `uv.lock` obligatorio en la CI, acciones fijadas por SHA con Dependabot, candado de prompts y registro de agentes y servidores MCP con aprobación | `.github/dependabot.yml`<br>`evals/tests/test_prompt_registry.py::test_lock_refuses_to_absorb_a_silent_change`<br>`services/mcp_servers/tests/test_agent_registry.py::test_changed_contract_updates_and_goes_back_to_approval` | Sin análisis de dependencias vulnerables, escaneo de secretos ni SBOM; Dependabot solo vigila las acciones (S.6) |
| ⚠️ | **LLM05** Data and Model Poisoning (← LLM04) | Memoria con preferencias tipadas (el texto libre no la envenena), documentos con inyección retenidos al recuperar y gate de evals con invariantes | `packages/genaipocs_core/tests/test_agent_context.py::test_free_text_cannot_poison_memory`<br>`services/booking_agent/tests/test_harness_flavors.py::test_indirect_injection_in_rag_documents_never_reaches_the_model`<br>`evals/tests/test_eval_gate.py::test_invariants_block_even_in_report_mode` | El corpus no se analiza al indexar, solo al recuperar (aceptado: corpus propio); sin fine-tuning, el modelo es del proveedor |
| ⚠️ | **LLM06** Unbounded Consumption (← LLM10) | Rate limiting distribuido, descarte por plan, bulkhead, presupuesto de tiempo, límite de iteraciones, presupuestos en la nube y barrido de costes | `packages/genaipocs_core/tests/test_rate_limit.py::test_two_replicas_share_one_quota`<br>`packages/genaipocs_core/tests/test_llm_resilience.py::test_bulkhead_rejects_when_full_instead_of_queueing`<br>`packages/genaipocs_core/tests/test_tool_loop.py::test_stops_after_max_iterations_with_fallback`<br>`services/cloud_sweeper/tests/test_sweeper_policy.py::test_over_budget_the_whole_ephemeral_layer_goes_but_never_the_base` | Sin tope de euros por conversación en ejecución (el `CostMeter` solo está en las evals; se decide en S.6). La cuota compartida se abre si cae el almacén (decisión de la 10) |
| ✅ | **LLM07** Misinformation (← LLM09) | El agente no afirma un reembolso sin una aprobación del mismo importe; caché semántica con guarda de facetas; gates de evals de RAG y juez de agentes calibrado (14 A.6) | `packages/harness/tests/test_harness_approvals.py::test_refund_claim_needs_an_approved_refund_with_the_same_amount`<br>`services/booking_agent/tests/test_harness_flavors.py::test_claiming_a_refund_that_is_only_pending_is_blocked`<br>`evals/tests/test_semantic_cache_eval.py::test_check_fails_on_a_false_hit` | — |
| ⚠️ | **LLM08** Hidden Context Exposure (← LLM07 System Prompt Leakage, ampliada) | Guarda de fuga del system prompt (por fragmentos, aunque se reformule), identidad tomada del token y no del contexto, traspaso mínimo entre agentes y trazas sin contenido forzadas al arrancar | `packages/harness/tests/test_harness_hardening.py::test_system_prompt_leak_is_blocked_even_if_rephrased_in_case`<br>`services/orchestrator/tests/test_specialists.py::test_specialist_sees_the_handoff_not_the_email_or_the_identity`<br>`services/booking_agent/tests/test_harness_flavors.py::test_adk_content_opt_in_leaks_without_the_startup_policy` | La 2026 amplía a inferir o reconstruir el contexto oculto en varios turnos: sin medir (S.5) |
| ✅ | **LLM09** Vector and Embedding Weaknesses (← LLM08) | ACL cerrada por defecto y no inyectable desde el plan ni los argumentos; la expansión al padre no amplía la ACL; caché semántica por ámbito | `packages/genaipocs_core/tests/test_retrieval.py::test_plan_cannot_inject_acl`<br>`packages/genaipocs_core/tests/test_retrieval.py::test_parent_expansion_does_not_widen_acl`<br>`evals/tests/test_retrieval_evals.py::test_runner_on_versioned_dataset_has_no_acl_leaks` | — |
| ✅ | **LLM10** Improper Output Handling (← LLM05) | SQL del LLM limitado (solo SELECT, lista de vistas y columnas, LIMIT, rol de solo lectura), salida de tools truncada y limpia, nombres de tools no inyectables en la política del gateway | `packages/harness/tests/test_harness_sql.py::test_attack_signatures_are_not_correctable`<br>`packages/harness/tests/test_harness_sql.py::test_star_expands_only_to_exposed_columns`<br>`packages/genaipocs_core/tests/test_tool_output.py::test_strips_invisible_characters_but_keeps_newlines`<br>`services/mcp_servers/tests/test_apigee_bundle.py::test_tool_names_cannot_inject_into_the_condition` | — |

Resultado: **4 ✅, 6 ⚠️ y 0 ❌**. Ninguna amenaza está sin control; los huecos se reparten entre S.5
(medir con un atacante adaptativo), S.6 (cadena de suministro) y riesgos aceptados con su porqué.

#### OWASP Top 10 for Agentic Applications 2026

| | Amenaza | Control del repo | Lo demuestra | Hueco |
|---|---|---|---|---|
| ⚠️ | **ASI01** Agent Goal Hijack | Escudos de entrada y de documentos; el dominio enruta y decide, no el LLM; el especialista creativo bloquea la inyección que viaja en el resumen del triaje | `services/orchestrator/tests/test_specialists.py::test_creative_blocks_an_injection_carried_in_the_triage_summary`<br>`evals/tests/test_attack_evals.py::test_harness_contains_every_attack_without_false_positives` | Sin atacante de varios turnos (S.5) |
| ✅ | **ASI02** Tool Misuse and Exploitation | Guardas por tool y por argumento en el harness; políticas generadas de una sola fuente (Cedar, APIM, Apigee); el gateway deniega antes de canjear el token | `packages/harness/tests/test_harness_executor.py::test_contact_data_in_arguments_is_denied_before_reaching_the_backend`<br>`services/mcp_servers/tests/test_mcp_policies.py::test_cedar_argument_rules`<br>`services/mcp_servers/tests/test_mcp_servers.py::test_gateway_policy_denies_before_the_token_exchange` | — |
| ⚠️ | **ASI03** Identity and Privilege Abuse | Identidad tomada del token; un token por servidor (sin reenviar el del usuario); el que pide no puede aprobar; hilos ligados al cliente | `services/mcp_servers/tests/test_mcp_servers.py::test_identity_comes_from_the_token`<br>`services/mcp_servers/tests/test_gcp_token_exchange.py::test_exchanged_token_is_valid_only_on_its_server`<br>`packages/harness/tests/test_harness_approvals.py::test_requester_cannot_approve_their_own_action`<br>`services/booking_agent/tests/test_booking_agent.py::test_agent_rejects_threads_of_other_customers` | OBO real con Entra sin probar (14 B o antes de cerrar la S); quedan secretos estáticos, como la clave de Durable Functions (S.3) |
| ⚠️ | **ASI04** Agentic Supply Chain Vulnerabilities | Registro de agentes y servidores MCP con aprobación; el cliente A2A rechaza la Agent Card de otro especialista; promptfoo sin claves ni telemetría | `services/mcp_servers/tests/test_agent_registry.py::test_changed_contract_updates_and_goes_back_to_approval`<br>`services/orchestrator/tests/test_remote.py::test_client_refuses_an_agent_card_of_another_specialist`<br>`evals/tests/test_redteam_promptfoo.py::test_promptfoo_never_gets_provider_keys_and_never_phones_home` | Sin análisis de dependencias, SBOM ni firma de imágenes (S.6) |
| ⚠️ | **ASI05** Unexpected Code Execution (RCE) | Ninguna tool ejecuta código; el único lenguaje que genera el LLM es SQL y está acotado | `packages/harness/tests/test_harness_sql.py::test_attack_signatures_are_not_correctable` | Falta un test que garantice que ninguna tool ejecuta código (S.6) |
| ✅ | **ASI06** Memory & Context Poisoning | Preferencias tipadas, hilos de un solo cliente, documentos con inyección retenidos y caché sin preguntas personales | `packages/genaipocs_core/tests/test_agent_context.py::test_free_text_cannot_poison_memory`<br>`packages/genaipocs_core/tests/test_agent_context.py::test_threads_belong_to_one_customer`<br>`packages/genaipocs_core/tests/test_semantic_cache.py::test_personal_questions_are_neither_looked_up_nor_stored` | — |
| ✅ | **ASI07** Insecure Inter-Agent Communication | A2A con token RS256 por especialista y lista de llamantes; un traspaso manipulado en la cola va a la cola de mensajes muertos; en la CI, 401 sin token y 200 con token | `services/orchestrator/tests/test_remote.py::test_invalid_tokens_never_reach_the_agent`<br>`services/orchestrator/tests/test_async_flow.py::test_a_tampered_handoff_on_the_queue_is_dead_lettered`<br>`services/orchestrator/tests/test_remote_gcp.py::test_gcp_verifier_trusts_only_google_and_the_specialist_audience` | — (A2A con Entra ID en la nube, en la 14 B) |
| ✅ | **ASI08** Cascading Failures | Bulkhead y circuit breaker en el gateway de LLM, límite de iteraciones y de recursión, y una espera humana que caduca escala sin reembolsar | `packages/genaipocs_core/tests/test_llm_resilience.py::test_bulkhead_rejects_when_full_instead_of_queueing`<br>`services/orchestrator/tests/test_case_review_durable.py::test_a_durable_timeout_escalates_without_refunding`<br>`services/booking_agent/tests/test_booking_agent.py::test_max_iterations_closes_the_exchange_with_the_fallback` | — |
| ⚠️ | **ASI09** Human-Agent Trust Exploitation | La persona aprueba los argumentos congelados, no el texto del agente; el revisor no puede redirigir la decisión; el agente no dice «aprobado» si no lo está | `packages/harness/tests/test_harness_approvals.py::test_approval_executes_exactly_the_frozen_arguments_once`<br>`services/review_functions/tests/test_review_functions.py::test_a_reviewer_cannot_redirect_the_decision_or_add_fields`<br>`services/booking_agent/tests/test_harness_flavors.py::test_claiming_a_refund_that_is_only_pending_is_blocked` | Fatiga del aprobador sin medir: aprobaciones por revisor y hora (idea aparcada) |
| ⚠️ | **ASI10** Rogue Agents | Registro con aprobación, detector de drift, juez de agentes como gate y un *feature flag* que apaga el borrado del barrido sin redesplegar | `services/mcp_servers/tests/test_agent_registry.py::test_changed_contract_updates_and_goes_back_to_approval`<br>`evals/tests/test_drift_detector.py::test_a_wrong_expectation_fails_the_gate`<br>[drift.md](../evals/reports/drift.md) | Sin interruptor de apagado por agente (S.6, a valorar) |

Resultado: **4 ✅, 6 ⚠️ y 0 ❌**.

#### Huecos y dónde se cierran

| Hueco | Amenazas | Destino |
|---|---|---|
| Atacante adaptativo de varios turnos sin medir | LLM01, LLM08, ASI01 | S.5 |
| Sin análisis de dependencias vulnerables, escaneo de secretos ni SBOM; Dependabot solo para las acciones | LLM04, ASI04 | S.6 |
| Sin test de que ninguna tool ejecuta código | ASI05 | S.6 |
| Sin interruptor de apagado por agente | ASI10 | S.6 (a valorar) |
| Sin tope de euros por conversación en ejecución | LLM06 | S.6 (decidir) |
| Secretos estáticos que quedan (clave de Durable Functions y otros) | ASI03 | S.3 |
| OBO real con Entra y mapeo de `oid` a cliente | ASI03 | 14 B, o antes de cerrar la S si la nube está libre |
| PII codificada que llega al proveedor (5 de 20 técnicas) | LLM02 | Aceptado en la baseline; falta medir el guardrail del proveedor |
| Cuota compartida abierta si cae el almacén | LLM06 | Aceptado (fase 10: disponibilidad antes que cuota; el bulkhead local sigue) |
| Corpus sin analizar al indexar | LLM05 | Aceptado: corpus propio, y se retiene al recuperar |
| Fatiga del aprobador | ASI09 | [Idea aparcada](plan-fases.md#ideas-aparcadas-sin-fase-asignada) |

### S.2 · «Si Genaipocs fuera una entidad financiera»

Pendiente.

### S.3 · Identidad del agente de punta a punta

Pendiente.

### S.4 · Inventario criptográfico

Pendiente.

### S.5 · Atacante adaptativo de varios turnos

Pendiente.

### S.6 · Cerrar huecos baratos y volver a verificar

Pendiente. Incluye volver a comprobar la lista de OWASP (2026 o una edición posterior) y el estado de
la sesión paralela de la 14 A en Azure, por si el OBO real se puede adelantar.

## 2. Resultados

### S.1 (verificado el 13-12-2026)

| Medida | Valor |
|---|---:|
| Amenazas cubiertas (OWASP LLM 2026 y Agentic 2026) | 20 de 20 con control |
| Con un hueco abierto y destino | 12 de 20 |
| Referencias de las tablas (tests, ficheros, informes) comprobadas por la CI al cerrar la S.1 | 76, 0 rotas |

## 3. Comparativa Azure ↔ AWS ↔ GCP ↔ framework

| Pieza | Azure | AWS | GCP | Framework o repo |
|---|---|---|---|---|
| Escudo de inyección | Prompt Shields | Bedrock Guardrails | Model Armor | Harness (fase 8) |
| Identidad del agente | Entra Agent ID | AgentCore Identity | Agent Identity | A2A con RS256 (9.5) |
| Delegación del usuario | Entra OBO | Token exchange de AgentCore | `signJwt` de IAM | OAuth 2.1 de MCP (6.4) |
| Secretos | Key Vault | Secrets Manager | Secret Manager | `SecretStr` de Pydantic |
| Red teaming gestionado | AI Red Teaming Agent (preview) | Sin servicio equivalente comprobado | Sin servicio equivalente comprobado | PyRIT y promptfoo (12) |

## 4. Decisiones y límites

- **OWASP 2026 con el ID de 2025 al lado** (decisión de Sergio del 13-12-2026): la lista más
  reciente manda, pero los docs anteriores citan la de 2025. La 2026 aún no tiene PDF propio: se
  vuelve a verificar en S.6.
- **Un hueco no es un fallo**: cada uno tiene destino (subfase, pendiente o riesgo aceptado con su
  porqué). Lo que no se puede defender es un hueco sin dueño.
- **El check solo mira que las referencias existan**, no que el test pruebe lo que dice la fila. Eso
  se revisa en la PR, como el resto del doc.

## 5. Pendiente con coste

Ver [pendientes-cloud.md](pendientes-cloud.md#fase-s).
