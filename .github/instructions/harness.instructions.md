---
applyTo: "packages/harness/**,packages/genaipocs_core/src/genaipocs_core/ports/guardrails.py,packages/genaipocs_core/src/genaipocs_core/ports/sql.py,packages/genaipocs_core/src/genaipocs_core/adapters/azure_content_safety.py,packages/genaipocs_core/src/genaipocs_core/adapters/bedrock_guardrails.py,packages/genaipocs_core/src/genaipocs_core/adapters/model_armor.py,services/booking_agent/src/booking_agent/guardrails.py,scripts/analytics_sql_demo.py"
description: "Agentic harness y guardrails (fase 8)."
---

# Harness (fase 8, paquete `harness`)

Doc: `docs/fase-8-harness.md`. El modelo **propone**; el código determinista **decide**.

## Piezas

- Validación: `Violation(code, message, path, correctable)`, `Validator[T, C]` (sync o async), `run_validators`, `parse_output` (JSON tolerante a vallas → Pydantic).
- Autocorrección: `generate_validated` (feedback con códigos, `max_attempts`; una violación `correctable=False` escala al momento). `staged` para pagar el juez LLM solo si lo determinista pasa.
- Tools: `GuardedExecutor` (`ToolGuard.check` antes de ejecutar; denegar = error `policy_denied` que vuelve al modelo; `MaxCallsPerTurn`, `ArgumentRules`; `ToolOutputGuard` para salidas de terceros). Se enchufa con `JournaledExecutor(inner=...)`. Los ejecutores sobrescriben `_execute` (no `execute`, que abre el span `execute_tool` de la fase 11).
- Turno: `GuardedRuntime` (guardas y filtros de entrada/salida sobre cualquier `AgentRuntime`; bloquear = `stop_reason="guardrail"`; **no** reintenta turnos). `TurnTrace` (`ContextVar`) recoge tools y hallazgos del turno.
- Reglas de Genaipocs en `harness/rules/`: `refunds.py`, `analytics.py` (SQL), `partner_email.py` (plantilla por construcción + validadores + juez de tono opcional), `case_reply.py` (respuesta del Creativo, fase 9), `writing.py` (tono y huecos de plantilla compartidos), `patterns.py`.
- SQL seguro: `harness/sql.py` `check_sql(sql, SqlPolicy)` con `sqlglot` (solo `SELECT`/`UNION`, allow-list de vistas, columnas y funciones, `LIMIT` forzado, esquema `analytics`); firmas de ataque no corregibles. Ejecución con `PostgresReadOnlySql`.
- Seguridad: `ContentShieldPort` (`HeuristicShield`, Azure Content Safety, Bedrock Guardrails, Model Armor de GCP en la 8.G1: endpoint regional, y sin `SUCCESS` ni coincidencias = `ShieldUnavailableError`), `prompt_guard`, `output_guard`, `system_prompt_leak_guard` (fase 12.4: bloquea una respuesta con 8 palabras seguidas del prompt de sistema; por eso `guarded_agent` exige `system_prompt`), `DocumentShield` (retiene solo el fragmento con instrucciones, `QUARANTINE_MARK`). PII: `RegexPiiDetector` (checksum NIF/NIE/Luhn; tarjetas por ventanas de 13-19 dígitos entre separadores), Presidio (extra `pii`), Sensitive Data Protection (`harness/pii_gcp.py`, 8.G2: *codepoints*, entidades con los nombres de Presidio), Azure Language (`harness/pii_azure.py`, 8.P1: `UnicodeCodePoint`, `text` comprobado contra el corte, umbral en el cliente) o Comprehend (`harness/pii_aws.py`, 8.P2: solo `es`/`en`, sin NIF/NIE, sin reintentos); los tres de nube, unidos a los patrones con `WithPatternFloor` en `build_pii_detector`; `pii_filter` (si un detector lanza `PiiUnavailableError`, redacta con patrones y marca `pii_fallback`).
- Normalización (`harness/normalize.py`, fase 12.4): `sanitize` (revela etiquetas Unicode, quita invisibles; es lo que llega al modelo, lo aplica `pii_filter`) y `detection_view` (NFKC carácter a carácter, misma longitud: solo para detectar). El escudo heurístico también pliega con `sanitize`. Riesgo residual aceptado: PII en base64 y dígitos cambiados por letras parecidas (`evals/baselines/attack-mutations-v1.json`).
- Human-in-the-loop: `harness/approvals.py` (`ApprovalGate` como última guarda → solicitud pendiente y error `approval_required`; `ApprovalService.decide` ejecuta los argumentos congelados; `ApprovalService.expire` caduca una pendiente sin ejecutarla (SLA de revisión, 9.G5; idempotente, no deshace una decisión); cuatro ojos, caducidad, compare-and-set; `PostgresApprovalStore`, migración 0005). La aprobación autoriza, no se salta la política del dominio.
- Composición: `booking_agent/guardrails.py` (`build_shield`, `build_pii_detector`, `UNTRUSTED_TOOLS`). Config `GUARDRAILS__SHIELD=heuristic|azure|bedrock|gcp`, `GUARDRAILS__PII=regex|presidio|gcp|azure|aws`, `GUARDRAILS__FAIL_OPEN` (por defecto falla cerrado), `CONTENT_SAFETY__*`, `AZURE_LANGUAGE__*`, `COMPREHEND__*`, `BEDROCK_GUARDRAIL__*`, `GCP_MODEL_ARMOR__*`, `GCP_SENSITIVE_DATA__*`. Terraform desactivado por defecto: `azure/content_safety.tf` (F0), `azure/language.tf` (`language_enabled`, F0; términos de IA responsable aceptados a mano), `aws/guardrails.tf`, `aws/comprehend.tf` (`comprehend_pii_enabled`, solo IAM) y `gcp/model_armor.tf` (`model_armor_enabled`; `model_armor_floor_setting_enabled` para la *floor setting* de Gemini).
- Email a partners: el LLM rellena solo `PartnerEmailDraft`; `render_partner_email` pone saludo, prefijo `[Genaipocs Partners]`, referencia, firma y pie RGPD (es/en). Solo redacta: el envío pasa por aprobación con cuatro ojos.

## Reglas

- El feedback al modelo nunca repite el dato sensible: describe el problema por código o categoría.
- Las violaciones de ataque (`correctable=False`) escalan al primer intento: reintentar enseña a esquivar.
- Toda guarda nueva lleva tests de ataque **y** controles benignos; `uv run python -m rag_evals.attacks --check` debe seguir contenido 100 % en los 7 sabores. Con modelo real: `--mode llm --budget-eur N` (informe en `evals/reports/<nube de LLM_PROVIDER>/llm/`).
- `GuardedRuntime` convierte `LLMContentFilterError` del proveedor en un bloqueo (`provider_content_filter`), nunca en un error. Escudos frente a frente: `uv run python -m rag_evals.shields [--shield azure|bedrock|gcp]` (una nube por ejecución, informe en `evals/reports/<nube>/`) sobre `evals/datasets/shield-cases-v1.jsonl`.
- Acciones irreversibles (reembolsos, envíos a partners, compras) solo con aprobación humana.
