# Fase 2 · Capa de modelos: Azure OpenAI vs Bedrock vs Gemini, LLM gateway, routing, caching y coste

**Objetivo:** que ninguna parte del sistema hable con un proveedor de modelos directamente. Todo pasa
por `LLMPort` y por un **gateway** que decide modelo, reintenta, cambia de proveedor, limita, traza y
calcula el coste de cada llamada. Los agentes de las fases 6–8 heredan todo esto sin saberlo.

Commits: `be68163 feat: fase 2 - capa de modelos, LLM gateway, model routing y prompt caching` y
`1f87a99 docs: cierre de la fase 2 con validación en cloud pendiente`. Pasada GCP (Gemini como
tercer proveedor): `7b000cd`, `2beec92` y `ea14f4e`, detalle en la [sección 10](#10-gcp-pasada-2g).
Pasada de paridad (router gestionado de las tres nubes): `a24a671`, `e6acf17` y el cierre,
detalle en la [sección 11](#11-paridad-pasada-2p).

## 1. Arquitectura: capas de cebolla

```mermaid
flowchart LR
  UC["Caso de uso"] -->|"LLMPort"| R["Routing<br/>cheap / strong"]
  R --> F["Fallback<br/>cadena de proveedores"]
  F -->|"por proveedor"| P["Pila por proveedor<br/>trazas, coste y rate limit"]
  P --> AZ["Azure OpenAI"]
  P --> BR["Bedrock"]
  P --> GE["Gemini"]
  P -.->|"generations"| LF[("Langfuse")]
```

Cada capa es un decorador que implementa el mismo `LLMPort` (como las políticas de APIM). El
montaje vive en un solo sitio: `adapters/llm_factory.build_gateway(settings)`.

| Capa | Clase (`application/llm/`) | Qué hace |
|---|---|---|
| Routing | `RoutingLLM` + `HeuristicClassifier` / `LLMClassifier` | Envía cada petición al modelo más barato capaz de resolverla |
| Fallback | `FallbackLLM` | Reintenta errores transitorios con backoff exponencial y *full jitter*; un 429 salta directamente al siguiente proveedor (su cuota sigue agotada); los errores no transitorios (400, credenciales) se propagan |
| Observabilidad | `ObservedLLM` + `LLMTracer` | Una *generation* por llamada: modelo, tokens (incluidos los cacheados), coste, latencia y error |
| Rate limit | `RateLimitedLLM` + `TokenBucket` | Límite en cliente por RPM y TPM (tokens estimados a ~4 caracteres/token) para no provocar 429 |
| Adaptador (`adapters/`) | `AzureOpenAILLM`, `BedrockConverseLLM`, `GeminiLLM` (2.G1) | SDK nativo, sin reintentos propios (`max_retries=0`): los reintentos son del gateway |

Errores tipados en `ports/llm.py`: `LLMError` → `LLMTransientError` → `LLMRateLimitError`. Cada
adaptador traduce los suyos; el gateway solo conoce estos.

> **Fase 10.1:** el gateway suma `CircuitBreakerLLM`, `ConcurrencyLimitedLLM` (bulkhead), espera
> máxima en `RateLimitedLLM` (backpressure), `Retry-After` y presupuesto de tiempo (`time_budget`).
> Detalle en el doc de la fase 10.

## 2. Los proveedores

| Aspecto | Azure OpenAI (Foundry) | Bedrock Converse | Gemini en Agent Platform (2.G) |
|---|---|---|---|
| SDK | `openai` (`AsyncAzureOpenAI`) | `boto3` `bedrock-runtime` (síncrono → `asyncio.to_thread`) | `google-genai` 2.x, `client.aio.models` (asíncrono nativo) |
| Autenticación | Entra ID: `DefaultAzureCredential` + token provider (sin claves) | Perfil de AWS SSO (`BEDROCK__PROFILE`) / IAM Role | ADC + *impersonation* de `genaipocs-dev-app` (`roles/aiplatform.user`), sin claves |
| Modelos (strong / cheap) | `gpt-4.1-mini` / `gpt-4.1-nano` | Claude Haiku 4.5 / Nova Lite (perfiles de inferencia `eu.`) | `gemini-4-hydrogen` / `gemini-3.5-flash-lite` (endpoint `global`) |
| Prompt caching | **Automático** para prefijos idénticos ≥ 1024 tokens; no se marca ni se desactiva; se lee en `prompt_tokens_details.cached_tokens` | **Explícito**: bloque `cachePoint` al final del prefijo estable; informa `cacheWriteInputTokens` y `cacheReadInputTokens` | **Implícito** (≥ 4096 tokens, *best-effort*, sin coste de escritura) y **explícito** con `CachedContent` (2.G3; Hydrogen no lo admite) |
| Tokens de entrada | Incluyen los cacheados | Excluyen lo leído/escrito en caché: el adaptador los suma (semántica OpenAI) | Incluyen los cacheados; los de razonamiento se suman a la **salida** |
| Structured outputs | `response_format` JSON Schema en modo `strict` | Tool use forzado (portable entre Claude y Nova) o `outputConfig` nativo | `response_json_schema` + `application/json` |
| Estado entre turnos | — | — | ***Thought signature*** en la primera `functionCall` de cada paso: hay que devolverla (si no, 400) |
| Temperatura | Se respeta | Se respeta | **Ignorada** en 3.5+ y Gemini 4 (no se envía); se controla `thinking_level` |

`ChatMessage(cache_checkpoint=True)` marca dónde termina el prefijo estable: en Bedrock se convierte
en `cachePoint`; en Azure y en la caché implícita de Gemini no hace nada (cachean solos). El mismo
código de aplicación aprovecha la caché de los tres.

## 3. Structured outputs

`application/llm/structured.py` `complete_structured(llm, messages, OutputModel)`:

- Esquema Pydantic → JSON Schema; `_to_strict` lo adapta al modo *strict* de OpenAI
  (`additionalProperties: false`, todos los campos `required`).
- Quita vallas de Markdown si el modelo las añade y valida con Pydantic.
- Si falla, reintenta con el error como feedback; `StructuredResult` guarda **todas** las llamadas
  (también las de corrección) para que el coste sea el real.

Caso de uso: `application/support_triage.py`. El LLM **solo extrae y clasifica** (`TicketTriage`:
intención, idioma, `order_id`, urgencia); qué hacer después lo decide el dominio.

## 4. Model routing

- `HeuristicClassifier` (por defecto): gratis, determinista y con latencia ~0. Mira solo el último
  mensaje del usuario (un prompt de sistema largo y cacheado no hace la petición más difícil):
  más de 1500 caracteres o palabras de razonamiento (`why`, `explain`, `compare`, `por qué`,
  `reclamación`...) ⇒ `strong`; si no, `cheap`.
- `LLMClassifier` (`LLM_GATEWAY__ROUTER=llm`): un modelo barato decide con salida estructurada
  (`RoutingVerdict`). Más preciso, pero añade una llamada. Si falla, elige `strong` (prima la calidad).
- Regla previa a cualquier clasificador (checkpoint 8→9): si el turno ofrece una tool **con
  efectos** (`read_only=False`, p. ej. `request_refund`), va a `strong`. Medido en Azure: con
  "quiero el reembolso de mi último pedido" (corto ⇒ `cheap`), `gpt-4.1-nano` inventó IDs y no
  llegó a pedir el reembolso (0/2); `gpt-4.1-mini` lo resolvió (2/2). Un error en una escritura
  cuesta más que la diferencia de precio (~0,001 $ por turno). Para que los turnos de solo
  lectura sigan yendo a `cheap`, el agente debe ofrecer las tools de escritura solo cuando la
  intención las necesita.

## 5. Coste por petición

`application/llm/pricing.py` `PriceTable`: USD por millón de tokens de entrada, salida, entrada
cacheada y escritura en caché; coincidencia por el prefijo más largo
(`gpt-4.1-mini-2025-04-14` → `gpt-4.1-mini`) y normalización de nombres de LiteLLM/Bedrock.

| Modelo | Entrada | Salida | Cacheada | Escritura en caché |
|---|---|---|---|---|
| `gpt-4.1-nano` | 0,10 | 0,40 | 0,025 | = entrada |
| `gpt-4.1-mini` | 0,40 | 1,60 | 0,10 | = entrada |
| `amazon.nova-lite` | 0,06 | 0,24 | 0,015 | = entrada |
| `anthropic.claude-haiku-4-5` | 1,00 | 5,00 | 0,10 | 1,25 |
| `gemini-3.5-flash-lite` | 0,30 | 2,50 | 0,03 | = entrada (la implícita no cobra escritura) |
| `gemini-4-hydrogen` | 1,50 | 7,50 | 0,075 | = entrada (la implícita no cobra escritura) |

Precios orientativos (revisar la página oficial: cambian y varían por región). Lección clave: en
Azure la caché es un 75 % más barata y gratis de escribir; en Claude es un 90 % más barata pero
**escribir cuesta un 25 % más**, así que solo compensa si el prefijo se reutiliza. En Gemini la
implícita es un 90–95 % más barata y gratis, pero no está garantizada; la explícita sí, a cambio de
pagar almacenamiento por hora (2.G3).

## 6. Dos motores de gateway (carriles B y C)

`LLM_GATEWAY__ENGINE`:

- `native` (carril B): las capas anteriores, código propio y probado con fakes.
- `litellm` (carril C): `adapters/litellm_gateway.py` sobre el `Router` de LiteLLM (reintentos,
  fallback y RPM/TPM declarativos). Sus excepciones heredan de las de `openai` y se traducen igual.
  Se envuelve en el mismo `ObservedLLM` y `RoutingLLM`, así que trazas y coste son comparables.
  `LITELLM_LOCAL_MODEL_COST_MAP=True`: sin descargas de red al importar.

Carril A (gestionado): **APIM como AI Gateway** (`azure-openai-token-limit`, `emit-token-metric`,
backends con balanceo y *circuit breaker*, caché semántica) y en AWS **cross-region inference
profiles** + cuotas de Bedrock (no hay un gateway gestionado equivalente a APIM; se usa API Gateway
o LiteLLM desplegado). En GCP, el **endpoint `global`** reparte la capacidad entre regiones y las
cuotas de tokens llegan con **Agent Gateway** (en preview; se monta en la 6.G2) o con Apigee.

**Comparativa Azure ↔ AWS ↔ GCP ↔ framework por carril:**

| Carril | Azure | AWS | GCP |
|---|---|---|---|
| A · Gestionado | APIM como AI Gateway (cuotas de tokens, balanceo, *circuit breaker*, caché semántica) | *Cross-region inference profiles* + cuotas de Bedrock; sin gateway gestionado equivalente (API Gateway o LiteLLM desplegado) | Endpoint `global` + Agent Gateway (preview, 6.G2) o Apigee |
| B · SDK nativo | `AzureOpenAILLM` (`openai`) dentro del gateway propio (`native`) | `BedrockConverseLLM` (`boto3`) dentro del gateway propio | `GeminiLLM` (`google-genai`) dentro del gateway propio |
| C · Framework | LiteLLM `azure/` (`LLM_GATEWAY__ENGINE=litellm`) | LiteLLM `bedrock/converse/` | LiteLLM `vertex_ai/` (2.G2) |

## 7. Observabilidad

`adapters/langfuse_tracer.py` (SDK v4): una *generation* por llamada con `usage_details`
(entrada, salida, cacheados) y `cost_details`. `CompositeTracer` envía a varios destinos (Langfuse +
contabilidad en memoria de los scripts). Sin claves configuradas ⇒ `NullTracer`. Langfuse corre en
local con `docker compose --profile observability up -d`.

## 8. Configuración

| Variable | Uso |
|---|---|
| `LLM_PROVIDER=azure\|aws\|gcp` | Proveedor principal |
| `LLM_GATEWAY__FALLBACK_PROVIDERS` | Cadena de respaldo en orden, separada por comas (`aws,gcp`; vacío = sin fallback) |
| `LLM_GATEWAY__ENGINE=native\|litellm`, `LLM_GATEWAY__ROUTER=heuristic\|llm` | Motor y clasificador |
| `LLM_GATEWAY__MAX_RETRIES`, `__REQUESTS_PER_MINUTE`, `__TOKENS_PER_MINUTE` | Reintentos y límites (ajustar a la cuota real) |
| `AZURE_OPENAI__ENDPOINT`, `__CHAT_DEPLOYMENT`, `__CHEAP_CHAT_DEPLOYMENT` | Azure (sin `API_KEY` ⇒ Entra ID) |
| `BEDROCK__REGION`, `__PROFILE`, `__CHAT_MODEL_ID`, `__CHEAP_CHAT_MODEL_ID` | Bedrock |
| `GCP__PROJECT`, `__IMPERSONATE_SERVICE_ACCOUNT` | Proyecto y cuenta de servicio a suplantar |
| `GEMINI__ENTERPRISE`, `__LOCATION`, `__CHAT_MODEL`, `__CHEAP_CHAT_MODEL`, `__THINKING_LEVEL`, `__CHEAP_THINKING_LEVEL`, `__TIMEOUT_SECONDS` | Gemini (sin `API_KEY` con Agent Platform) |
| `GEMINI__CACHE=implicit\|explicit`, `GEMINI__CACHE_TTL_SECONDS` | Caché de Gemini (2.G3) |
| `LANGFUSE__HOST`, `__PUBLIC_KEY`, `__SECRET_KEY` | Trazas |

## 9. Scripts (con coste; pedir confirmación)

- `scripts/llm_cache_benchmark.py --provider azure|aws|gcp --tier strong --runs 5`: el mismo manual de
  políticas (~10 k tokens) con caché (prefijo idéntico + `cache_checkpoint`) y sin ella (nonce al
  principio). Mide tokens cacheados, latencia y coste.
- `scripts/llm_gateway_demo.py --limit 20`: triaje de emails de soporte por el gateway completo
  (routing, structured outputs, fallback, rate limit, trazas); compara la intención predicha con la
  esperada. Repetir con `LLM_GATEWAY__ENGINE=litellm`.

Tests sin red: adaptadores con clientes falsos, gateway (fallback, backoff, 429, token bucket con
reloj inyectado), precios, routing, structured outputs y factoría.

### Resultados en Azure (18-10-2026)

Foundry en `swedencentral`, despliegues **DataZoneStandard** de 200 K TPM, Entra ID sin claves
(checkpoint 8→9). Trazas en Langfuse local (107 *generations* con uso y coste). Gasto total: ~0,06 $.

**Prompt caching** (`llm_cache_benchmark.py`, manual de ~9 K tokens, 5 llamadas por modo):

| Tier | Modo | Tokens cacheados | Coste | Latencia p50 |
|---|---|---|---|---|
| `strong` (`gpt-4.1-mini`) | sin caché | 0 % | 0,0183 $ | 897 ms |
| `strong` (`gpt-4.1-mini`) | con caché | 78,7 % (98 % desde la 2.ª llamada) | 0,0077 $ (**−58 %**) | 654 ms (−27 %) |
| `cheap` (`gpt-4.1-nano`) | sin caché | 0 % | 0,0046 $ | 496 ms |
| `cheap` (`gpt-4.1-nano`) | con caché | 78,7 % (98 % desde la 2.ª llamada) | 0,0019 $ (**−59 %**) | 462 ms (−7 %) |

- Azure cachea solo, sin marcar nada y sin coste de escritura: la 1.ª llamada con caché ya es
  "normal" y las siguientes leen 8 832 tokens cacheados (bloques de 128 tras los primeros 1 024).
- El ahorro de latencia es mayor en el modelo grande: el prefijo pesa más en su tiempo de proceso.

**Gateway** (`llm_gateway_demo.py`, triaje de 20 emails de soporte):

| Motor | Router | Acierto | Llamadas | `nano` / `mini` | Coste |
|---|---|---|---|---|---|
| `native` | heurístico | 20/20 | 20 | 18 / 2 | 0,00152 $ |
| `litellm` | heurístico | 20/20 | 20 | 18 / 2 | 0,00149 $ |
| `native` | LLM | 20/20 | 40 | 38 / 2 | 0,00217 $ (+42 %) |

- Los dos motores son equivalentes en calidad, enrutado y coste: la elección es de control y
  operación, no de resultados.
- El router LLM llega a la misma decisión que la heurística (las 2 quejas van a `mini`) con el doble
  de llamadas: en este caso **no compensa**. Se justificaría si la heurística enrutara mal.

**Hallazgo: 429 con 50 K TPM.** Con ~10 K tokens por petición, 50 K TPM son ~5 peticiones por
minuto: las 5 llamadas sin caché agotaron el minuto y la siguiente devolvió 429. Dos correcciones:

1. **Dimensionar la capacidad según la carga** (200 K TPM). En los despliegues Standard la capacidad
   no se paga: solo limita, dentro de la cuota de la suscripción.
2. **Todo cliente pasa por el limitador** (`RateLimitedLLM`), también el benchmark, con
   `LLM_GATEWAY__TOKENS_PER_MINUTE` por debajo de la capacidad (150 K, 25 % de margen): el *token
   bucket* admite una ráfaga del tamaño del cubo **más** la recarga, y Azure cuenta por ventana.

## 10. GCP (pasada 2.G)

**Objetivo:** Gemini como tercer proveedor detrás del mismo `LLMPort`, para que routing, fallback,
trazas y coste funcionen igual con las tres nubes. Coste 0: todo se prueba con dobles.

| Subfase | Commit | Qué |
|---|---|---|
| 2.G1 | `7b000cd` | Adaptador `GeminiLLM`, *thought signatures* en el puerto, precios y rol de IAM |
| 2.G2 | `2beec92` | Gateway con tres proveedores, fallback en cadena y LiteLLM `vertex_ai/` |
| 2.G3 | `ea14f4e` | Caché implícita frente a explícita (`CachedContent`) y benchmark `--provider gcp` |

Resultados: solo locales (dobles construidos desde la documentación; suite completa en verde). Las
medidas reales (caché, gateway, firmas) están en [pendientes](pendientes-cloud.md#fase-2-gcp) y se
anotarán aquí, como los [resultados en Azure](#resultados-en-azure-18-10-2026).

### 10.1 Verificación previa (14-11-2026)

| Comprobado | Resultado | Consecuencia |
|---|---|---|
| Modelos | Los del plan (`gemini-3.1-pro`, `gemini-3-flash`) no eran IDs válidos: la gama es Gemini 4 (`carbon`, `argon`, `hydrogen`), 3.8 Flash, 3.5 y 3.1 Flash-Lite; 3 Flash es *legacy* | `gemini-4-hydrogen` (GA desde el 12-11-2026) / `gemini-3.5-flash-lite`, los que Google recomienda para proyectos nuevos; juez provisional `gemini-4-argon` (5.G1). Plan B: `gemini-3.8-flash` |
| Precios | Argon dobla el 1-12-2026 y 3.8 Flash el 1-1-2027 | La tabla ya lleva los precios nuevos |
| Regiones | Gemini 4 solo en `global` y en las multirregiones `us`/`eu` | `GEMINI__LOCATION=global`; `eu` (~+10 %) es la respuesta de residencia de datos para Genaipocs |
| SDK | `google-genai` 2.34 (3.3 publicada; ADK 2.14 exige `<3`). `Client(enterprise=True)` sustituye a `vertexai=True`. Sin `retry_options` hace un solo intento. Si `aiohttp` está instalado, lo usa en asíncrono | `GEMINI__USE_VERTEX` → `GEMINI__ENTERPRISE`; errores de transporte de `httpx` **y** `aiohttp` |
| *Thought signatures* | Gemini 3/4 dan 400 si no se devuelve la firma de la primera `functionCall` de cada paso; duplicarla también da 400. Para historial de otro modelo, `skip_thought_signature_validator` ("último recurso") | `ToolCall.signature` en el puerto |
| Muestreo | Hydrogen y 3.5+ **ignoran** `temperature`/`top_p`/`top_k` y Google anuncia 400 en generaciones futuras | El adaptador no los envía |
| Razonamiento | Hydrogen piensa en `high` por defecto y rechaza `minimal`; Flash-Lite piensa en `minimal`, que puede cortar un bucle de tools antes de tiempo | `thinking_level=low` en los dos, por tier; se calibra en la nube |
| Caché | Implícita desde 4096 tokens; Hydrogen **no admite** la explícita | La 2.G3 mide la explícita con el modelo barato |

### 10.2 Adaptador `GeminiLLM` (2.G1)

`adapters/gemini.py`, con `adapters/gcp_auth.py` (ADC + *impersonation*, compartido con las fases
siguientes de la pasada):

- **Mensajes:** los `SYSTEM` van a `system_instruction`; `ASSISTANT` → turno `model` con su texto y
  sus `functionCall`; los `TOOL` consecutivos (llamadas en paralelo) se agrupan en un único turno
  `user` de `functionResponse`, en orden y con `id` y `name` (el nombre se recupera del historial).
  La salida va en `{"output": ...}` y un fallo en `{"error": ...}`, la convención de Gemini.
- ***Thought signatures*:** la firma (bytes) viaja en base64 en `ToolCall.signature`, para que el
  historial siga siendo JSON (`agentcore_memory` lo serializa con `asdict`). Al reenviar el
  historial se coloca solo en la primera llamada de cada paso. Si falta (historial de Azure o
  Bedrock tras un fallback a mitad de conversación), se pone el valor ficticio documentado.
- **Uso y coste:** entrada = `prompt_token_count` (ya incluye los cacheados) + tokens de tools
  integradas; salida = respuesta + razonamiento (`thoughts_token_count`), que también consume
  `max_output_tokens`. Las partes `thought` no forman parte del texto.
- **Errores:** 429 → `LLMRateLimitError` con `retry_after` desde `RetryInfo.retryDelay`;
  408/5xx (incluido 504 `DEADLINE_EXCEEDED`) y errores de transporte → `LLMTransientError`;
  `block_reason` (incluido `MODEL_ARMOR`) o `finish_reason` de seguridad → `LLMContentFilterError`;
  `MALFORMED_FUNCTION_CALL` → transitorio (suele salir al repetir); credenciales → `LLMError`.
- **Streaming:** `generate_content_stream`; la firma puede llegar en una parte de texto vacía al
  final, que no se emite.

```powershell
uv run pytest packages/genaipocs_core/tests/test_gemini_adapter.py packages/genaipocs_core/tests/test_llm_factory.py
terraform -chdir=infra/terraform/gcp validate   # roles/aiplatform.user para genaipocs-dev-app
```

**Límites conocidos** (se abordan cuando toca):

- Las firmas de las partes de **texto** finales no se conservan (el puerto no las transporta). Google
  no las valida (sin 400), pero avisa de que perderlas degrada el razonamiento entre turnos.
- ~~Los puentes de los sabores de framework (fase 7) reconstruyen `ToolCall` sin firma.~~
  **Resuelto en la 7.G1** ([fase 7](fase-7-agentes.md#7g1--thought-signatures-a-través-de-los-sabores)):
  los cuatro puentes la conservan y un test lo comprueba por sabor.
- En Gemini 4 la firma va ligada al prefijo: **compactar** el historial con el mismo modelo da 400
  salvo `prefix_mismatch_behavior="DROP"` en `ThinkingConfig`. **Al hacer la 7.G1 (21-11-2026)**
  esa opción ya no estaba documentada ni en ningún SDK: al compactar se quitan las firmas del
  historial conservado y `GeminiLLM` manda el validador de *skip*.

### 10.3 Gateway con tres proveedores (2.G2)

```mermaid
flowchart LR
  R["RoutingLLM"] --> F["FallbackLLM"]
  F -->|"1.º"| AZ["Azure OpenAI"]
  F -->|"2.º"| BR["Bedrock"]
  F -->|"3.º"| GE["Gemini"]
```

- **Cadena de respaldo:** `LLM_GATEWAY__FALLBACK_PROVIDERS=aws,gcp` (antes
  `FALLBACK_PROVIDER`, de un solo valor). `provider_chain()` pone el principal delante y no repite
  ninguno; cada eslabón lleva su pila de resiliencia (breaker, bulkhead, cuota, trazas). Un 429
  salta al siguiente sin reintentar; un 5xx se reintenta con backoff y después salta
  (`test_fallback_walks_a_chain_of_three_clouds`).
- **Carril C (LiteLLM):** `vertex_ai/<modelo>` con `vertex_project` y `vertex_location`
  (credenciales por ADC), o `gemini/<modelo>` con clave si `GEMINI__ENTERPRISE=false`. El
  `thinking_level` de cada tier viaja como `reasoning_effort` del despliegue, que LiteLLM traduce
  al `thinkingLevel` de Gemini. Los *fallbacks* del Router son la misma cadena por tier
  (`azure-cheap → [aws-cheap, gcp-cheap]`).
- **Firmas en LiteLLM:** las incrusta en el id de la llamada (`<id>__thought__<firma>`, pensado para
  clientes OpenAI) y en `provider_specific_fields`. `LiteLLMGateway` las separa: el id limpio va a
  `ToolCall.id` y la firma a `ToolCall.signature`, como en el carril B. Un id con ~100 caracteres
  de base64 rompería el salto a Bedrock, que solo admite `[a-zA-Z0-9_-]`. Al reenviar, la firma va
  en `provider_specific_fields`, donde LiteLLM la busca (comprobado con su propia conversión a
  Gemini en `test_litellm_gateway.py`), y solo si existe: a Azure no le llega ningún campo extra.
- **Trazas y coste:** sin cambios. `ObservedLLM` ya etiqueta cada *generation* con
  `provider`/`tier` y `llm_gateway_demo.py` imprime la cadena y el coste por ruta, así que Langfuse
  muestra `gcp:strong` igual que `azure:strong`.

```powershell
$env:LLM_PROVIDER="azure"; $env:LLM_GATEWAY__FALLBACK_PROVIDERS="aws,gcp"
uv run python scripts/llm_gateway_demo.py --limit 20                  # con coste: pedir confirmación
$env:LLM_GATEWAY__ENGINE="litellm"; uv run python scripts/llm_gateway_demo.py --limit 20
```

**Límites del carril C** (LiteLLM):

- LiteLLM reenvía la temperatura del puerto con un aviso de parámetro obsoleto (el modelo la
  ignora). En el carril B no se envía.
- No aplica `GCP__IMPERSONATE_SERVICE_ACCOUNT`, porque solo acepta credenciales en JSON y no un
  objeto. Suplanta quien configure ADC (`gcloud auth application-default login
  --impersonate-service-account=...`), y el adaptador lo avisa en el log.

### 10.4 Caché implícita frente a explícita (2.G3)

| | Implícita (por defecto) | Explícita (`GEMINI__CACHE=explicit`) |
|---|---|---|
| Cómo | Gemini cachea solo los prefijos repetidos | Recurso `CachedContent` con el prefijo; las peticiones lo citan por nombre |
| Acierto | *Best-effort*: no garantizado | Garantizado mientras viva (TTL) |
| Escritura | Gratis | A precio de entrada, una vez por caché |
| Lectura | 90 % de descuento | 90 % de descuento |
| Almacenamiento | — | Por millón de tokens y hora (1 $ en `gemini-3.5-flash-lite`) |
| Modelos | Todos (≥ 4096 tokens) | Gemini 3.x; **no Gemini 4** |
| Equivalente | Azure (automática) | Bedrock `cachePoint`, pero como recurso aparte con su propio ciclo de vida |

- **`adapters/gemini_cache.py`** (`ExplicitCache`): un `CachedContent` por prefijo (hash de modelo,
  sistema, turnos hasta el último `cache_checkpoint`, tools y `tool_config`). Lo crea la primera
  petición y lo reutilizan las siguientes hasta 30 s antes de caducar; después se recrea.
- **Lo que se congela:** con `cached_content`, Gemini no admite `system_instruction`, `tools` ni
  `tool_config` en la petición (400), así que van dentro de la caché. Un cambio en las tools es
  otra caché. Si el prefijo no es exacto (un `SYSTEM` después de la marca, resultados de tools a
  caballo de ella o nada detrás), la petición sigue con la implícita.
- **Nunca rompe una petición:** si no se puede crear (Gemini 4, prefijo por debajo del mínimo,
  cuota, red), se usa la implícita y se avisa en el log. Un 400 por modelo o por prefijo no se
  reintenta; un 429 o un fallo de red, sí, en la siguiente petición.
- **Coste:** la petición que crea la caché suma los tokens escritos a la entrada y los marca como
  `cache_write_tokens`: `PriceTable.cost` cobra escritura + lectura + lo no cacheado sin contar nada
  dos veces. El almacenamiento no depende de las peticiones, sino del tiempo que vive la caché:
  `PriceTable.storage_cost(model, tokens, seconds)`, que el benchmark suma al borrarla.
- **Límite:** el registro vive en el proceso, así que cada réplica crea su propia caché del mismo
  prefijo. En producción se compartiría el nombre (p. ej. en Redis, como la cuota de la 10.1)
  para pagar un solo almacenamiento.
  **Resuelto en la [10.G3](fase-10-escala.md#7-gcp-pasada-10g):** `GEMINI__CACHE_REGISTRY=redis`
  comparte el registro en el Redis/Valkey de escala.

```powershell
uv run python scripts/llm_cache_benchmark.py --provider gcp --tier cheap --gemini-cache implicit
uv run python scripts/llm_cache_benchmark.py --provider gcp --tier cheap --gemini-cache explicit
uv run python scripts/llm_cache_benchmark.py --provider gcp --tier strong   # Hydrogen: implícita
```

**Cuándo compensa cada una** (con los precios de `gemini-3.5-flash-lite` y un manual de ~9 K
tokens): la explícita paga ~0,0027 $ de escritura y ~0,009 $ por hora de almacenamiento, y ahorra
~0,0024 $ por petición frente a no cachear. Compensa a partir de unas 5 peticiones por hora con el
mismo prefijo, o cuando el acierto de la implícita sea bajo (Google no lo garantiza). Con tráfico
continuo, como el del asistente de Genaipocs, la implícita suele bastar y no cuesta nada. Las
cifras reales saldrán del benchmark en la nube.

## 11. Paridad (pasada 2.P)

**Objetivo:** comparar el routing propio (sección 4) con el **router gestionado** de cada nube, un
clasificador entrenado por el proveedor que elige el modelo de cada petición, detrás del mismo
`LLMPort`. Coste 0: todo con dobles; lo real va a [pendientes](pendientes-cloud.md#fase-2-paridad).

| Subfase | Commit | Qué |
|---|---|---|
| 2.P1 | `a24a671` | Alcance: router gestionado sí; "mismo modelo por otra nube" y modelos de decisión, a [extras](conectores-candidatos.md#mismo-modelo) |
| 2.P2 | `e6acf17` | `LLM_GATEWAY__ROUTER=managed`: `ManagedRoutingLLM`, router por nube, modelo elegido y tarifa en el coste |
| 2.P3 | (cierre) | Terraform del `model-router` (azapi), demo `--router`, este apartado, preguntas y pendientes |

```mermaid
flowchart LR
  T["Turno"] --> D{"¿Tools de escritura?"}
  D -->|"sí (regla de dominio)"| S["Modelo potente propio"]
  D -->|"no"| R["Router gestionado de la nube"]
  R -->|"elige"| M["Modelo de la familia"]
  R -.->|"si falla"| R2["Router de la siguiente nube"]
```

| Pieza | Dónde |
|---|---|
| `ManagedRoutingLLM` (regla de dominio delante del router) | `application/llm/routing.py` |
| Router por nube, sin capas | `adapters/llm_factory.build_managed_router_llm` |
| Modelo elegido en Bedrock (`trace.promptRouter.invokedModelId`) | `adapters/bedrock.py` (`_invoked_model`) |
| Model Optimizer (`model_selection_config`) | `adapters/gemini.py` (`GeminiLLM.router_from_settings`) |
| Tarifa del router en el coste | `application/llm/pricing.py` (`RouterPrice`, `PriceTable.routed_cost`) y `ObservedLLM(router=...)` |
| Despliegue `model-router` (modo y subconjunto) | `infra/terraform/azure/foundry.tf` (`model_router_enabled`), test en `tests/model_router.tftest.hcl` |
| Demo comparativa | `scripts/llm_gateway_demo.py --router heuristic managed` |

### 11.1 Verificación previa (28-11-2026)

| Comprobado | Resultado | Consecuencia |
|---|---|---|
| Bedrock Intelligent Prompt Routing | GA. Solo **dos modelos de la misma familia**: Nova Lite/Pro (en la UE, perfiles en `eu-west-1`, `eu-central-1` y `eu-west-3`) o Llama (solo EE. UU.). **Sin Claude** 4.x/5.x. Optimizado solo para inglés. No está en `eu-north-1` | En AWS se compara con Nova (decisión de Sergio) y se documenta como hallazgo. Afecta a la región de la fase 13 |
| Tarifa de Bedrock | **1 $ por 1000 peticiones** (página de precios), además del modelo | `RouterPrice(per_request=0.001)` |
| Terraform `aws` 6.67 | Sin recurso de prompt router (`CreatePromptRouter` sí está en botocore) | Router por defecto por ARN (`BEDROCK__PROMPT_ROUTER_ARN`), sin IaC |
| Foundry model router | `model-router` `2025-11-18` GA (retirada el 20-05-2027), 45 modelos, modos `balanced`/`quality`/`cost` y subconjunto. El campo `model` de la respuesta dice qué modelo contestó. Con Data Zone nunca enruta a Claude | Despliegue DataZoneStandard con el subconjunto `gpt-4.1-nano` + `gpt-4.1-mini` (los del routing propio); desde la 14 A.2, `gpt-5.6-luna` + `gpt-5.6-terra` |
| Tarifa de Azure | 0,14 $/M de entrada en Global y **0,154 $/M en Data Zone**, además del modelo | `RouterPrice(per_million_input=0.154)` |
| `azurerm` 4.x | `azurerm_cognitive_deployment` no modela `properties.routing` | `azapi_resource` con la API `2025-10-01-preview` |
| Model Optimizer (GCP) | `model-optimizer-exp-04-09`, **experimental**; el ejemplo oficial no cambia desde el 06-11-2025. `google-genai` 2.34 trae `model_selection_config` y también `routing_config.auto_mode` (solo Enterprise) | Se implementa con `model_selection_config` (el del ejemplo oficial); cuál responde se valida en la nube |

### 11.2 Qué se construye (2.P2–2.P3)

- **`LLM_GATEWAY__ROUTER=managed`** (solo con `engine=native`; LiteLLM es el carril C y el router
  gestionado, el A). `ManagedRoutingLLM` mantiene la regla de la sección 4: un turno con tools de
  escritura va al `strong` propio. El router no la conoce y podría elegir el modelo pequeño para un
  reembolso. El resto va al router de cada nube de la cadena, con su pila de resiliencia: si el de
  una nube falla, el fallback salta al de la siguiente.
- **El modelo elegido es el de la respuesta.** Azure lo devuelve en `model`; Bedrock, en
  `trace.promptRouter.invokedModelId` (también en streaming); Gemini, en `model_version`. Con eso
  `PriceTable` encuentra el precio del modelo real, y `routed_cost` le suma la tarifa del router.
- **Gemini:** el router decide el razonamiento, así que con Model Optimizer no se envía
  `thinking_level` ni se usa la caché explícita (va ligada a un modelo concreto).
- **Terraform:** `model_router_enabled` (desactivado) despliega `model-router` con el SKU de Foundry,
  modo `balanced` y el subconjunto de los modelos propios, para comparar decisiones con los mismos
  candidatos. `terraform test` lo planifica con proveedores simulados.

```powershell
uv run pytest packages/genaipocs_core/tests/test_llm_managed_router.py
terraform -chdir=infra/terraform/azure test
# Con coste (pedir confirmación): los mismos emails por los dos modos
uv run python scripts/llm_gateway_demo.py --limit 20 --router heuristic managed
```

### 11.3 Comparativa: routing propio frente a router gestionado

| | Propio (heurístico, sección 4) | Azure · Foundry model router | AWS · Bedrock prompt router | GCP · Model Optimizer |
|---|---|---|---|---|
| Quién decide | Nuestro código (longitud y palabras clave) | Clasificador de Microsoft | Predicción de calidad de AWS | Clasificador de Google |
| Candidatos | Los dos tiers de la nube | Hasta 45 modelos (subconjunto configurable) | **Dos de la misma familia** (Nova Lite/Pro) | Modelos de Gemini |
| Ajuste | Código y tests | Modo `balanced`/`quality`/`cost` + subconjunto | Modelo de respaldo + diferencia de calidad | Preferencia calidad / equilibrio / coste |
| Tarifa | 0 | 0,154 $/M de entrada (Data Zone) | 1 $ por 1000 peticiones | Sin tarifa publicada |
| Regla de dominio | Dentro (`requires_strong`) | No la conoce: va delante | No la conoce: va delante | No la conoce: va delante |
| Estado | Medido en Azure (20/20) | GA | GA (solo inglés) | Experimental |

**Comportamiento por proveedor** (se rellena al ejecutar la demo en la nube; ver
[pendientes](pendientes-cloud.md#fase-2-paridad)): OpenAI en Azure, Nova (Amazon) en AWS y Gemini en
GCP, con los mismos 20 emails de triaje.

| Nube y modelos | Modo | Acierto | Reparto de modelos | Coste | p50 |
|---|---|---|---|---|---|
| Azure (`gpt-4.1-nano` / `mini`) | heurístico | 20/20 | 18 / 2 | 0,00152 $ | — |
| Azure (`gpt-5.6-luna` / `terra`, 14 A.2) | heurístico | 20/20 | 18 / 2 | 0,0059 $ | 894 ms / 1.700 ms |
| Azure (`gpt-5.6-luna` / `terra`, 14 A.2) | gestionado | 20/20 | 15 / 5 | 0,0116 $ | ~1.140 ms |
| AWS (Nova Lite / Pro) | gestionado | pendiente | pendiente | pendiente | pendiente |
| GCP (Gemini) | gestionado | pendiente | pendiente | pendiente | pendiente |

### 11.4 Hallazgos

- **La tarifa de Bedrock cambia la cuenta.** Un turno corto de triaje (500 tokens de entrada y 100
  de salida) cuesta 0,000054 $ en Nova Lite; el router añade 0,001 $, unas **18 veces** el modelo.
  Frente a "siempre Nova Pro", desviar una petición a Lite ahorra 0,74 $/M de entrada y 2,96 $/M de
  salida: con 100 tokens de salida, solo compensa por encima de **~950 tokens de entrada**, y eso
  si todas se desviaran. Frente a nuestra heurística, que ya manda casi todo al barato gratis, no
  puede ganar en coste: su valor estaría en acertar donde la heurística falla.
- **En Azure la tarifa es por token**, y en Data Zone (0,154 $/M) supera al precio de entrada de
  `gpt-4.1-nano` (0,10 $/M): con tráfico que casi siempre va al modelo barato, el router más que
  duplica el coste de entrada. Compensa con un catálogo grande (45 modelos) que no queremos
  mantener a mano, o en modo `quality` para tareas críticas.
- **El *lock-in* no es simétrico.** El router de Azure mezcla proveedores (OpenAI, Anthropic,
  Meta...); el de AWS solo una familia y sin Claude, que es el modelo potente de Genaipocs en AWS;
  el de GCP solo Gemini y en experimental. Cada nube vende su router para su catálogo.
- **El router no sustituye a la regla de dominio.** Ningún router sabe que `request_refund` tiene
  efectos: la decisión de "esto va al modelo potente" sigue siendo nuestra.
- **Idioma:** el de Bedrock está optimizado para inglés, y Genaipocs atiende en varios idiomas. Hay
  que medirlo con los emails en español antes de fiarse.

## 12. Decisiones (para defenderlas)

- **Gateway como decoradores del puerto**: cada responsabilidad se prueba aislada y el orden es
  explícito (el rate limit va por proveedor, debajo del fallback; las trazas registran cada intento).
- **Reintentos solo en una capa**: SDKs con `max_retries=0`; si no, los reintentos se multiplican.
- **429 ≠ 5xx**: reintentar un 429 contra el mismo despliegue empeora la saturación.
- **Routing heurístico por defecto**: el clasificador LLM se justifica solo si el ahorro supera su coste.
- **Coste calculado por nosotros**, no solo el que reporta el proveedor: permite presupuestos por
  petición (`CostMeter` en las evals de la fase 5) y comparar proveedores.
- **Prefijo estable primero** en los prompts: condición para que cualquier caché funcione (la base
  del context engineering de la fase 7).
- **El estado opaco del proveedor viaja en el puerto** (`ToolCall.signature`), no en un canal
  aparte: el historial es el único sitio que sobrevive a reintentos, fallback y checkpoints.
- **Fallback como cadena ordenada**, no como "un respaldo": con tres nubes, el orden es una
  decisión de negocio (coste, residencia de datos, calidad medida) y se cambia por configuración.
- **Una optimización de coste nunca tumba una petición**: si la caché explícita no se puede crear,
  se sigue con la implícita y se avisa en el log.
- **Verificar modelos y API al empezar, no al planificar**: el plan de GCP tenía cinco días y los
  modelos que nombraba ya no eran válidos.
- **El router gestionado va detrás de la regla de dominio** (2.P): delega la elección del modelo,
  nunca la de "esto tiene efectos". Y su tarifa entra en el coste por petición, porque sin ella la
  comparación con el routing propio sería engañosa.
- **Subconjunto igual al routing propio** (2.P): para comparar decisiones, el router gestionado
  elige entre los mismos modelos; ampliar el catálogo es otro experimento.

## 13. Pendiente con coste (validación en cloud)

- [x] Azure: Foundry con `gpt-4.1-mini` y `gpt-4.1-nano`, benchmark de caché, demo del gateway con
  los dos motores y trazas en Langfuse (resultados arriba).
- [ ] AWS: `aws configure sso`, habilitar Claude Haiku 4.5 y Nova Lite en Bedrock (`eu-west-1`) y
  repetir ambos scripts con `--provider aws` (comparar `cachePoint` explícito frente a la caché
  automática de Azure y el coste de escritura de Claude).
- [ ] Fallback real entre proveedores (`LLM_GATEWAY__FALLBACK_PROVIDERS=aws,gcp`), cuando haya
  AWS y GCP.
- [ ] ~~Valorar migrar Langfuse a la imagen v4 en la fase 11.~~ Aplazado: tras la fase 11, el
  Langfuse local sigue en v3; la migración está en los
  pendientes de la fase 11 ([pendientes-cloud.md](pendientes-cloud.md)).
- [ ] GCP: prueba de humo de los dos modelos de Gemini y respuestas reales capturadas para
  sustituir los dobles ([pendientes](pendientes-cloud.md#fase-2-gcp)).
- [ ] Paridad (2.P): los routers gestionados de las tres nubes con la demo comparativa
  ([pendientes](pendientes-cloud.md#fase-2-paridad)). Azure, hecho en la
  [14 A.2](fase-14-a-azure-creditos.md#14-a2-medido-el-08-12-2026): acierta igual que el
  heurístico y cuesta el doble.

## 14. Preguntas y respuestas

Las preguntas técnicas y de negocio/stakeholders de esta fase, con sus respuestas modelo, están en
[preguntas y respuestas · fase 2](preguntas-y-respuestas.md#fase-2).
