# Fase 6 · Tool calling avanzado, servidores MCP, OAuth y MCP Gateway

Cómo deja Genaipocs que un LLM consulte y modifique el backend de ticketing de forma segura: el
modelo propone, el backend valida, autoriza, ejecuta y sanea. Las mismas tools se usan en proceso
(bucle propio), por MCP (tres servidores FastMCP) y detrás de un gateway (propio, AgentCore, APIM,
Apigee o Agent Gateway).

> Estado: todo lo local está completo, probado (tests + contenedores) y en CI, también lo de GCP
> ([pasada 6.G](#9-gcp-pasada-6g)). La ejecución con LLM real en AWS y GCP, el IdP en la nube
> (Entra ID / Cognito / Identity Platform) y los gateways gestionados están **pendientes de
> validación con coste** (ver el final).

| Subfase | Commit | Qué |
|---|---|---|
| 6.1 | `2f0d1dc` | Tool calling manual en Azure OpenAI y Bedrock con tools de ticketing |
| 6.2 | `05dfbfc` | Servidores MCP `catalog`, `ticketing` y `refunds` con FastMCP |
| 6.3 | `c06ad2a` | OAuth 2.1 en los servidores MCP y agente mínimo (carril B) |
| 6.4 | `afc3009` | MCP Gateway propio, AgentCore Gateway y APIM; cierre de la fase |

Los resultados en Azure (18-10-2026) son del [checkpoint 8→9](fase-9-8-checkpoint.md).

## 1. Piezas

| Pieza | Qué hace | Código |
|---|---|---|
| Tool calling en el puerto | `complete(..., tools=ToolConfig)`, `Role.TOOL`, `ToolCall`; Azure OpenAI, Bedrock Converse, Gemini (`GeminiLLM`, 2.G1) y LiteLLM | [ports/llm.py](../packages/genaipocs_core/src/genaipocs_core/ports/llm.py) |
| Tools tipadas | Esquema strict desde Pydantic; identidad en `ToolContext`, nunca en el esquema | [registry.py](../packages/genaipocs_core/src/genaipocs_core/application/tools/registry.py) |
| Bucle manual (carril B) | Lecturas en paralelo acotado, escrituras en serie, timeouts, errores tipados, límite de iteraciones | [loop.py](../packages/genaipocs_core/src/genaipocs_core/application/tools/loop.py) |
| Saneamiento | Invisibles fuera, textos y listas acotados sin romper el JSON | [tool_output.py](../packages/genaipocs_core/src/genaipocs_core/domain/tool_output.py) |
| Tools de ticketing | 6 tools con proyección de salida y propiedad del pedido | [ticketing.py](../packages/genaipocs_core/src/genaipocs_core/application/tools/ticketing.py) |
| Servidores MCP | `catalog`, `ticketing`, `refunds` (FastMCP 4, Streamable HTTP), contratos versionados | [genaipocs_mcp](../services/mcp_servers/src/genaipocs_mcp), [contracts/](../services/mcp_servers/contracts) |
| OAuth 2.1 | Resource servers JWT (firma, `iss`, `exp`, `aud` por servidor, scopes), RFC 9728 | [auth.py](../services/mcp_servers/src/genaipocs_mcp/auth.py) |
| MCP Gateway propio | Agregación, token exchange por servidor, rate limit y auditoría | [gateway.py](../services/mcp_servers/src/genaipocs_mcp/gateway.py) |
| Agente mínimo | Descubre tools MCP y las usa con el mismo bucle | [support_agent](../services/support_agent/src/support_agent) |
| Gateways gestionados (IaC) | AgentCore Gateway (AWS), APIM (Azure), Agent Gateway y Apigee (GCP), desactivados por defecto | [aws/mcp_gateway.tf](../infra/terraform/aws/mcp_gateway.tf), [azure/mcp_gateway.tf](../infra/terraform/azure/mcp_gateway.tf), [gcp/mcp_gateway.tf](../infra/terraform/gcp/mcp_gateway.tf) |
| Token por servidor en GCP | `GcpTokenExchanger` (`signJwt`) e Identity Platform de entrada (6.G2) | [gcp.py](../services/mcp_servers/src/genaipocs_mcp/gcp.py) |
| Proxies de Apigee | Un bundle por servidor generado desde su contrato (6.G3) | [apigee.py](../services/mcp_servers/src/genaipocs_mcp/apigee.py) |

## 2. El bucle de tools hecho a mano

```mermaid
sequenceDiagram
    participant U as Cliente
    participant A as ToolLoop
    participant M as LLM
    participant E as ToolExecutor
    participant API as ticketing_api
    U->>A: pregunta (+ identidad autenticada)
    A->>M: mensajes + esquemas de tools
    M-->>A: tool_calls [list_my_orders, search_events]
    par lecturas en paralelo
        A->>E: list_my_orders
        E->>API: GET /customers/{id del token}/orders
    and
        A->>E: search_events
        E->>API: GET /events
    end
    E-->>A: resultados saneados (o errores tipados)
    A->>M: resultados como mensajes TOOL
    M-->>A: tool_calls [request_refund]
    A->>E: escritura (en serie, con timeout "incierto")
    E->>API: POST /orders/{id}/refunds (decide la política de dominio)
    A->>M: resultado
    M-->>A: respuesta final
```

Diferencias entre proveedores que el adaptador oculta:

| Concepto | Azure OpenAI | Bedrock Converse | Gemini (`google-genai`) |
|---|---|---|---|
| Definir tools | `tools[].function` + `strict` | `toolConfig.tools[].toolSpec` | `Tool(function_declarations=[...])` con `parameters_json_schema` |
| Forzar uso | `tool_choice: "required"` / función | `toolChoice: {any}` / `{tool}` | `FunctionCallingConfig(mode=ANY)` / `allowed_function_names` |
| Petición del modelo | `message.tool_calls` (argumentos en texto JSON) | bloques `toolUse` (argumentos como objeto) | partes `function_call` (argumentos como objeto) con `thought_signature` que hay que devolver |
| Resultado | mensaje `role: tool` | `toolResult` dentro de un turno `user`, con `status: error` | `function_response` dentro de un turno `user`, con `output` o `error` |
| Varias a la vez | `parallel_tool_calls` | varios `toolUse`; los resultados se agrupan en **un** turno `user` | varias `function_call`; las respuestas se agrupan en **un** turno `user` |

Decisiones:

- **El modelo nunca elige identidad.** `customer_id` sale del token; un pedido ajeno responde igual
  que uno inexistente (no revela existencia).
- **Errores como datos.** `unknown_tool`, `invalid_arguments`, `timeout`, `not_found`, `rejected`,
  `unavailable`… vuelven al modelo para que corrija o explique; los fallos internos no filtran trazas.
- **Escrituras.** En serie y nunca reintentadas tras un timeout: el resultado es *incierto*.
- **Proyección.** Las tools devuelven solo lo que el modelo necesita (sin email ni `venue_id`).
- **Límite de iteraciones.** Si el modelo entra en bucle, se escala a un humano.

## 3. Servidores MCP

| Servidor | Puerto | Tools | Scope | Efecto |
|---|---|---|---|---|
| `catalog` | 8101 | `search_events`, `get_event`, `list_sessions` | `catalog:read` | lectura |
| `ticketing` | 8102 | `list_my_orders`, `get_order` | `orders:read` | lectura, datos personales |
| `refunds` | 8103 | `request_refund` | `refunds:write` | escritura |

- El servidor MCP es **solo transporte**: usa el mismo `ToolExecutor` que el bucle local.
- Las anotaciones MCP (`readOnlyHint`, `destructiveHint`, `idempotentHint`) salen de `read_only`.
- `tools/list` está versionado en `contracts/*.json`: cambiar nombre, descripción o esquema es un
  cambio deliberado (`python -m genaipocs_mcp.contracts --update`) y CI lo comprueba.
- Una imagen (`services/mcp_servers/Dockerfile`) y un contenedor por servidor (`--profile mcp`).

## 4. OAuth 2.1 en MCP

- Cada servidor es un **resource server**: valida firma, `iss`, `exp`, `aud` y scope antes de
  ejecutar nada, y publica sus metadatos en `/.well-known/oauth-protected-resource/mcp` (RFC 9728).
- **Un audience por servidor** (`api://genaipocs-mcp/{server}`): un token de `ticketing` no sirve en
  `refunds`. Es la defensa contra el *token passthrough* que prohíbe la especificación MCP.
- En local, `DevTokenIssuer` hace de authorization server (clave RSA en `.secrets/`, ignorado por
  Git). En la nube, Entra ID o Cognito (`MCP__ISSUER` + `MCP__JWKS_URI`) o, en GCP, Identity
  Platform a la entrada del gateway y `signJwt` para el token de cada servidor
  ([6.G2](#6g2--token-por-servidor-con-signjwt-e-identity-platform)).

<a id="5-mcp-gateway-propio-frente-a-agentcore-gateway-frente-a-apim"></a>

## 5. MCP Gateway: propio, AgentCore Gateway, APIM, Apigee y Agent Gateway

Un gateway pone **un único punto de control** entre los agentes y los servidores MCP: autenticación,
autorización, cuotas, auditoría, descubrimiento y, a veces, búsqueda semántica de tools.

```mermaid
flowchart LR
    Agent[Agente] -- "token aud=gateway<br/>scopes: los 3" --> GW[MCP Gateway]
    GW -- "token exchange<br/>aud=catalog, catalog:read" --> C[catalog]
    GW -- "aud=ticketing, orders:read" --> T[ticketing]
    GW -- "aud=refunds, refunds:write" --> R[refunds]
```

Los gateways gestionados no encajan todos en el mismo sitio: unos agregan y cambian el token, otros
publican cada servidor por separado y Agent Gateway gobierna la salida del agente:

```mermaid
flowchart LR
  AG["Agente"] -->|"token del gateway"| P["Propio o AgentCore Gateway (AWS)"]
  P -->|"token por servidor (exchange u OBO)"| S["Servidores MCP"]
  AG -->|"token del propio servidor"| AP["APIM (Azure) o Apigee (GCP): uno por servidor"]
  AP --> S
  RT["Agente en Agent Runtime (GCP)"] -->|"salida gobernada: IAM v3 por tool"| AGW["Agent Gateway"]
  AGW --> S
```

| Capacidad | B · Gateway propio (FastMCP) | A · AgentCore Gateway (AWS) | A · API Management (Azure) | A · Apigee (GCP) | A · Agent Gateway (GCP) |
|---|---|---|---|---|---|
| Endpoint para el agente | uno, con las tools de los tres | uno, con las tools de todos los *targets* | uno **por servidor** (`/genaipocs-{server}/mcp`) | uno **por servidor** (`/genaipocs-{server}`) | ninguno: gobierna la **salida** del agente hacia cada servidor registrado |
| Autenticación de entrada | `JWTVerifier` (audience del gateway) | `CUSTOM_JWT` (OIDC discovery, audience, scopes, claims) | política `validate-jwt` | `VerifyJWT` (JWKS de la cuenta del gateway, `aud` y `scope` del servidor) | identidad del agente (Agent Identity, SPIFFE + mTLS) |
| Credencial hacia el servidor | token exchange (dev STS; en GCP, `signJwt`) | OAuth **token exchange (OBO)**, client credentials, API key o SigV4 | reenvía el token del propio servidor (APIM es su puerta) | reenvía el token del propio servidor | auth providers de Agent Identity: API key, 2LO o **3LO** (consentimiento guardado, no OBO) |
| Token passthrough a MCP | no | **no admitido** para destinos MCP | no aplica (mismo audience) | no aplica (mismo audience) | no aplica |
| Descubrimiento | proxy en cada `tools/list` | `DEFAULT` (sincronizado) o `DYNAMIC` (en cada llamada) | passthrough del servidor | passthrough; con productos de API, `tools/list` filtrado | Agent Registry (toolspec declarado o registro automático de Cloud Run/GKE) |
| Búsqueda semántica de tools | no | `search_type = SEMANTIC` (no compatible con `DYNAMIC`) | no | no | búsqueda en Agent Registry |
| Políticas | middleware: rate limit por usuario, auditoría | interceptores Lambda, *policy engine* Cedar | XML: `rate-limit-by-key`, cuotas, IP, caché, transformaciones | XML: `ParsePayload` (MCP), lista de tools, `SpikeArrest`, cuotas por tool en productos | IAM v3 por agente, servidor, método o tool; Model Armor como extensión |
| Otros orígenes de tools | — | OpenAPI, Lambda, Smithy, API Gateway, conectores | REST API de APIM convertida en MCP | OpenAPI → MCP (*MCP Discovery Proxy*) | servidores MCP de Google (registro automático) |
| Coste en reposo | 0 (un contenedor más) | ~0, pago por llamada | Developer ~50 $/mes (Consumption **no** admite MCP) | evaluación gratis 60 días; pago por uso ~365 $/mes por entorno | no publicado (preview) |
| IaC | código + compose | `aws_bedrockagentcore_gateway` (+ `_target`, `_oauth2_credential_provider`) | `azapi_resource` (`Microsoft.ApiManagement/service/apis@2025-09-01-preview`, `type = "mcp"`) | `google_apigee_*` + bundle generado (`genaipocs_mcp.apigee`) | `google_network_services_agent_gateway`, `google_agent_registry_service` |

Lectura:

- **AgentCore Gateway** es el más cercano a nuestro gateway propio: agrega servidores y hace OBO,
  así cada servidor recibe un token con su audience y el usuario original. Con OBO y sin 2LO hay
  que usar `listing_mode = DYNAMIC` (no hay token de usuario en la sincronización de fondo).
- **APIM** es un API gateway con soporte MCP: brilla en políticas (cuotas, IP, transformaciones,
  observabilidad con App Insights) y en convertir REST en MCP, pero publica cada servidor por
  separado y no hace OBO de serie. Hay que desactivar el log del cuerpo de respuesta (rompe el
  streaming) y no admite *workspaces* ni prompts MCP.
- **Propio**: sin coste y totalmente controlable; a cambio, hay que operar y securizar el STS y
  mantener las políticas en código. Útil como referencia y para entornos sin gateway gestionado.
- **Apigee** es el APIM de GCP: un proxy por servidor, con la ventaja de entender MCP
  (`ParsePayload` saca la tool del JSON-RPC y los productos de API filtran `tools/list` y ponen
  cuotas por tool). Caro en reposo fuera de la evaluación.
- **Agent Gateway** no es un endpoint que agrega: es la puerta de **salida** de agentes que corren
  en Google Cloud, con registro obligatorio de destinos y permisos de IAM por agente y por tool.
  Se parece más a un *egress proxy* con identidad que a AgentCore Gateway (detalle en la
  [pasada 6.G](#9-gcp-pasada-6g)).

Uso en local (sin coste):

```powershell
uv run python -m genaipocs_mcp.auth --customer cus_0121338 --server gateway   # crea .secrets/
$env:MCP__AUTH="jwt"; docker compose --profile mcp up -d --build              # 3 servidores + gateway
# Si el 8000 del host está ocupado: API en otro puerto y MCP_TICKETING_API_URL=http://host.docker.internal:8010
# Agente (tiene coste): uv run python -m support_agent --gateway --customer cus_0121338 "..."
```

## 6. Equivalencias Azure ↔ AWS ↔ GCP ↔ framework

| Concepto | Azure | AWS | GCP | Framework (fase 7) |
|---|---|---|---|---|
| Tool calling | Azure OpenAI `tools` | Bedrock Converse `toolConfig` | Gemini `function_declarations` + *thought signatures* | LangChain `bind_tools`, Strands `@tool`, MAF `AIFunction`, ADK `FunctionTool` |
| Bucle de tools | Foundry Agent Service (gestionado) | AgentCore Runtime / Bedrock Agents | Agent Runtime (7.G) | LangGraph `ToolNode`, Strands agent loop |
| Servidor MCP alojado | Container Apps / Functions | AgentCore Runtime (MCP) / ECS | Cloud Run (`--functional-type=mcp-server` lo registra en Agent Registry) | FastMCP |
| Cliente MCP | tool `mcp` de Foundry | AgentCore Gateway / Strands `MCPClient` | `McpToolset` de ADK | `MultiServerMCPClient`, `McpToolset` (nuestro) |
| MCP Gateway | API Management | AgentCore Gateway | Apigee (proxy MCP) / Agent Gateway + Agent Registry | gateway propio (FastMCP `ProxyProvider`) |
| Registro de servidores MCP | API Center (6.P1) | AWS Agent Registry (6.P1) | Agent Registry (6.G3) | `contracts/*.json` |
| OAuth saliente (3LO) | Credential manager de APIM (6.P3) | AgentCore Identity (`AUTHORIZATION_CODE`, 6.P3) | Agent Identity 3LO (6.P3) | `genaipocs_mcp.third_party` (elicitación por URL) |
| IdP / OBO | Entra ID On-Behalf-Of | Cognito + AgentCore Identity (token exchange) | Identity Platform + `signJwt` (sin OBO nativo); Agent Identity 3LO para terceros | `DevTokenIssuer` (solo local) |

## 7. Resultados en Azure (18-10-2026)

API de ticketing local, servidores MCP en Docker con `MCP__AUTH=jwt` (emisor y STS de
desarrollo) y Azure OpenAI con el gateway; trazas y coste en Langfuse.

| Prueba | Resultado |
|---|---|
| `tool_loop_demo` · "¿Qué pedidos tengo?" | `list_my_orders` y respuesta correcta; 0,0002 $ con `nano` |
| `tool_loop_demo` · "Quiero el reembolso de mi último pedido" (antes del arreglo) | ❌ `nano` pasó la sesión `ses_0018361` a `get_event` (o un `evt_` deducido de ella, o el ID de ejemplo de la descripción) y se rindió; `mini` igual hasta corregir el prompt |
| Mismo caso (después) | ✅ `list_my_orders` → `request_refund` → la política del dominio lo rechaza (categoría sin reembolso) y el agente lo explica; 0,0012 $ |
| `support_agent` sin y con `--gateway` | ✅ 6 tools descubiertas en los 3 servidores; el gateway valida el token del cliente y emite uno nuevo por servidor (token exchange); mismo resultado |
| Langfuse | 51 *generations* con modelo, tokens y coste |

Lo que no se ve con modelos falsos (cada uno con su test):

| Hallazgo | Arreglo |
|---|---|
| Patrón de ID genérico (`^[a-z]{3}_...`): un `ses_` pasaba la validación de `get_event` | Prefijo exacto por tipo (`^evt_`, `^ord_`): el error de validación llega al modelo antes de llamar a la API. Contratos MCP actualizados de forma deliberada |
| La descripción traía un ID de ejemplo (`evt_0000123`) y `nano` lo usó literal | Sin IDs de ejemplo completos: "empieza por `evt_`, tal cual lo devolvió otra tool" |
| El modelo quería consultar la política del evento antes de pedir el reembolso, pero desde un pedido no se llega al evento | Prompt: para reembolsar basta `request_refund` (la política la aplica el dominio); nunca construir un ID a partir de otro |
| `nano` sigue fallando la escritura aunque las tools estén bien | Routing: un turno con tools con efectos va al modelo potente ([fase 2](fase-2-modelos.md#4-model-routing)) |

## 8. Pendiente de validación con coste

- Ejecutar los mismos agentes con Bedrock (AWS).
- Registrar los servidores MCP en Entra ID (App ID URI y scopes; `scp` admite otros formatos de
  nombre) y en Cognito (resource server + scopes); probar OBO de extremo a extremo. Aplazado a
  la fase 14 (App Registrations como código con `azuread`). Preparado: `EntraOboExchanger`
  (`OnBehalfOfCredential` por petición, scopes `<App ID URI>/<scope>`) y el gateway ya entrega al
  exchanger el token de entrada, que es lo que exige un OBO real. Falta decidir cómo llega el
  `customer_id` (claim de extensión o tabla `oid` → cliente).
- Publicar los servidores por HTTPS (fases 13 y 14) y aplicar `mcp_gateway_enabled` (AWS) y
  `apim_enabled` (Azure) con confirmación; medir latencia y coste frente al gateway propio.
- Tool de compra con `Idempotency-Key` estable y aprobación humana (fase 8).
- GCP: agentes con Gemini, token por servidor con `signJwt` e Identity Platform, Agent Gateway y
  Apigee ([pendientes de la 6.G](pendientes-cloud.md#fase-6-gcp)).

## 9. GCP (pasada 6.G)

**Objetivo:** el mismo agente de tools con Gemini, el token por servidor con identidades de
Google y los gateways gestionados de GCP. Coste 0: todo con dobles; lo real, en
[pendientes](pendientes-cloud.md#fase-6-gcp).

| Subfase | Commit | Qué |
|---|---|---|
| 6.G1 | `4428442` | Bucle de tools y `support_agent` con Gemini de punta a punta |
| 6.G2 | `10fac9a` | `GcpTokenExchanger` (`signJwt`) e Identity Platform como IdP de clientes |
| 6.G3 | `8214d2b` | Agent Gateway + Agent Registry y Apigee en Terraform |
| Cierre | `adb7a0d` | Estado, índice y lecciones |

### Verificación previa (20-11-2026)

| Comprobado | Resultado | Consecuencia |
|---|---|---|
| `GeminiLLM` (2.G1) | Ya traduce tools paralelas, *thought signatures* y resultados agrupados | La 6.G1 no toca el adaptador: prueba el bucle entero |
| Google STS ([`token`](https://docs.cloud.google.com/iam/docs/reference/sts/rest/v1/TopLevel/token)) | RFC 8693, pero solo cambia un token externo por un *access token* de Google (federación) o lo acota con *Credential Access Boundaries* | **No hay OBO** como Entra o AgentCore Identity: no emite un JWT con el audience de un servidor nuestro |
| [`signJwt`](https://docs.cloud.google.com/iam/docs/reference/credentials/rest/v1/projects.serviceAccounts/signJwt) de IAM Credentials | GA; firma con la clave gestionada de la cuenta de servicio (sin secretos), `exp` ≤ 12 h y JWKS público por cuenta | Base del `GcpTokenExchanger` (6.G2, decidido con Sergio): el gateway hace de STS sin claves |
| [Agent Identity](https://docs.cloud.google.com/iam/docs/agent-identity-overview) *auth manager* | Broker de credenciales (API key, 2LO, **3LO** con consentimiento del usuario) para que un agente llame a un tercero | Contraste con OBO: delegación por consentimiento guardado, no por intercambio; Terraform en la 6.G3 |
| [Agent Gateway](https://docs.cloud.google.com/gemini-enterprise-agent-platform/govern/gateways/agent-gateway-overview) | Modos `AGENT_TO_ANYWHERE` y `CLIENT_TO_AGENT`; Cloud Run en *Limited Preview*; exige registrar los servidores en Agent Registry | Terraform desactivado por defecto; validarlo pide un agente en Agent Runtime (7.G4) |
| Provider `google` 8.11 | `google_network_services_agent_gateway`, `google_agent_registry_service`/`_binding`, `google_agent_identity_auth_provider`, `google_apigee_*`, `google_identity_platform_config` | Todo con el provider GA |
| [Apigee y MCP](https://docs.cloud.google.com/apigee/docs/api-platform/apigee-mcp/apigee-mcp-overview) | Proxy MCP (también delante de un servidor propio) con política por tool y productos de API; evaluación gratis 60 días, pago por uso ~365 $/mes por entorno | Equivalente de APIM; `apigee_enabled = false` |

### 6.G1 · Bucle de tools y `support_agent` con Gemini

```powershell
uv run pytest packages/genaipocs_core/tests/test_gemini_tool_loop.py services/support_agent
# Con coste (pendientes-cloud.md), API de ticketing y servidores MCP levantados:
$env:LLM_PROVIDER="gcp"; uv run python scripts/tool_loop_demo.py --customer cus_0000001 "Quiero el reembolso de mi último pedido"
$env:LLM_PROVIDER="gcp"; $env:MCP__AUTH="jwt"; uv run python -m support_agent --gateway --customer cus_0121338 "¿Qué pedidos tengo?"
```

- **Una conversación de reembolso en tres turnos** (`test_gemini_tool_loop.py`): dos lecturas
  en paralelo con la firma solo en la primera llamada, los dos resultados juntos y en orden en
  un turno `user`, la escritura en serie con su propia firma y, en el último turno, el historial
  con **las dos firmas, cada una en su paso**. Es lo que daría `400` en la nube si una capa
  (bucle, puente, checkpoint) perdiera `ToolCall.signature`.
- **Routing con los dos tiers de Gemini**: un turno que ofrece `request_refund` va siempre a
  `gemini-4-hydrogen`; solo con lecturas, a `gemini-3.5-flash-lite` (la regla que salió del
  fallo de `nano` en Azure).
- **Errores como datos**: el `ses_` que `nano` pasó como pedido en Azure llega a Gemini como
  `functionResponse` con `error` (no `output`) y no ejecuta la tool.
- **`support_agent` por MCP con Gemini**: los esquemas que publican los servidores llegan tal
  cual como `parameters_json_schema` (sin reescribirlos) y el reembolso se completa con
  identidad del token. Usan `pattern`, `anyOf` con `null`, `minimum`/`maximum` y
  `additionalProperties: false`; que Gemini los acepte todos solo se ve en la nube (pendiente).

### 6.G2 · Token por servidor con `signJwt` e Identity Platform

```mermaid
sequenceDiagram
    participant U as Cliente (app)
    participant IP as Identity Platform
    participant GW as MCP Gateway
    participant IAM as IAM Credentials
    participant S as Servidor MCP
    U->>IP: login (correo y contraseña)
    IP-->>U: ID token (aud = proyecto, claim customer_id)
    U->>GW: MCP + ID token
    GW->>GW: valida firma, iss, aud y exp con el JWKS de Identity Platform
    GW->>IAM: signJwt(cuenta del gateway, aud y scope del servidor, sub = cliente, act = gateway)
    IAM-->>GW: JWT firmado con la clave gestionada por Google
    GW->>S: MCP + JWT del servidor
    S->>S: valida con el JWKS público de la cuenta del gateway
```

```powershell
uv run pytest services/mcp_servers/tests/test_gcp_token_exchange.py packages/genaipocs_core/tests/test_config.py
terraform -chdir=infra/terraform/gcp validate
# Con nube (pendientes-cloud.md): apply y después
terraform -chdir=infra/terraform/gcp output mcp_env   # variables del gateway y de los servidores
$env:MCP__AUTH="jwt"; $env:MCP__EXCHANGER="gcp"; $env:GCP__IMPERSONATE_SERVICE_ACCOUNT="<mcp_gateway_service_account>"
uv run python -m genaipocs_mcp gateway
```

| Pieza | Qué hace | Código |
|---|---|---|
| `GcpTokenExchanger` | `TokenExchanger` de GCP: claims (`iss` = cuenta del gateway, `sub` = cliente, `aud` y `scope` del servidor, `exp` corto, `jti`, `act`) firmados con `signJwt` | [gcp.py](../services/mcp_servers/src/genaipocs_mcp/gcp.py) |
| `IamCredentialsSigner` | `POST projects/-/serviceAccounts/{cuenta}:signJwt` con `httpx` y el token de ADC (sin SDK nuevo); errores tipados (`TokenExchangeError`) | [gcp.py](../services/mcp_servers/src/genaipocs_mcp/gcp.py) |
| `gateway_auth` | Token de entrada del gateway con su propio IdP (`MCP__GATEWAY_AUTH__*`); sin ellas, el mismo que los servidores (Entra, Cognito, local) | [auth.py](../services/mcp_servers/src/genaipocs_mcp/auth.py) |
| `MCP__EXCHANGER=dev\|gcp` | Elige el STS al arrancar el gateway; el de desarrollo, solo en local | [\_\_main\_\_.py](../services/mcp_servers/src/genaipocs_mcp/__main__.py) |
| `mcp_gateway.tf` | Cuenta `genaipocs-dev-mcp-gw`, rol propio con **solo** `iam.serviceAccounts.signJwt` sobre sí misma, suplantación para desarrolladores, Identity Platform (`identity_platform_enabled`) y salida `mcp_env` | [mcp_gateway.tf](../infra/terraform/gcp/mcp_gateway.tf) |

Decisiones y hallazgos:

- **Por qué `signJwt` y no STS.** Google STS solo cambia un token externo por un *access token*
  de Google (para llamar a APIs de Google). Nuestros servidores necesitan un JWT con **su**
  audience y **su** scope, que es lo que hacen Entra OBO y AgentCore Identity. Con `signJwt`, el
  gateway es el STS, pero **sin claves**: la privada la custodia Google, rota sola y cada firma
  queda en los registros de auditoría de IAM.
- **`act` en el token** (RFC 8693 §4.1): el servidor ve quién actúa (el gateway) y en nombre de
  quién (el cliente). En el 3LO del *auth manager* de Agent Identity, esa cadena depende de qué
  proveedor se configuró, no está en el propio token.
- **Identity Platform autentica, no autoriza.** Sus ID tokens llevan `aud` = proyecto y ningún
  scope: el gateway exige un usuario válido de **ese** proyecto
  (`MCP__GATEWAY_AUTH__REQUIRE_SCOPES=false`) y decide él qué scope recibe cada servidor. Con
  Entra o Cognito, el scope ya viene en el token de entrada.
- **El `customer_id` como *custom claim*** (`MCP__GATEWAY_AUTH__CUSTOMER_CLAIM=customer_id`): el
  backend lo fija una vez con el Admin SDK al dar de alta al cliente. Resuelve lo que quedó abierto
  con Entra (mapear `oid` → cliente). Un usuario sin ese claim no recibe ningún token de servidor.
- **Metadatos RFC 9728**: el `iss` de `signJwt` es el correo de la cuenta, no una URL, así que
  los servidores anuncian Identity Platform como authorization server
  (`MCP__AUTHORIZATION_SERVER`), que es donde se autentica el usuario.
- **Mínimo privilegio**: un rol propio con solo `signJwt`. `roles/iam.serviceAccountTokenCreator`
  daría además `getAccessToken` y `signBlob`, es decir, actuar como la cuenta en todo Google Cloud.
- **Identity Platform no se apaga**: activarlo en un proyecto no se deshace ni con `destroy`; por
  eso va detrás de `identity_platform_enabled = false`.
- Tests sin red: un firmador con clave RSA local hace de IAM Credentials (misma forma de JWT, con
  `kid`) y los JWKS se sirven desde memoria con las URLs reales de Google; servidores y gateway
  validan con el `JWTVerifier` de verdad (audience cruzado, otro proyecto, caducado, sin claim).

### 6.G3 · Carril A: Agent Gateway + Agent Registry y Apigee

```powershell
uv run pytest services/mcp_servers/tests/test_apigee_bundle.py
uv run python -m genaipocs_mcp.apigee --signer <mcp_gateway_service_account>   # → .tmp/apigee/*.zip
terraform -chdir=infra/terraform/gcp validate
# Con nube (pendientes-cloud.md): mcp_server_urls (fase 15) y agent_gateway_enabled / apigee_enabled = true
```

| Pieza | Qué hace | Código |
|---|---|---|
| Agent Registry | Un `google_agent_registry_service` por servidor con su toolspec **generado desde `contracts/*.json`** (nombre, descripción, `inputSchema` y las anotaciones MCP como `isReadOnly`/`isDestructive`...) | [mcp_gateway.tf](../infra/terraform/gcp/mcp_gateway.tf) |
| Agent Gateway | `AGENT_TO_ANYWHERE` asociado al registro regional (`agent_gateway_enabled`, `agent_gateway_region`) | [mcp_gateway.tf](../infra/terraform/gcp/mcp_gateway.tf) |
| Bundles de Apigee | Un proxy por servidor: `ParsePayload` (MCP) → `VerifyJWT` del token del servidor → `RaiseFault` si `tools/call` pide una tool fuera del contrato → `SpikeArrest` por cliente; destino en un TargetServer (sin URLs en el bundle); zip reproducible | [apigee.py](../services/mcp_servers/src/genaipocs_mcp/apigee.py) |
| Apigee | Organización de **evaluación** sin VPC peering, instancia, entorno, grupo de entornos, TargetServers, proxies y despliegues (`apigee_enabled`) | [mcp_gateway.tf](../infra/terraform/gcp/mcp_gateway.tf) |

Hallazgos (21-11-2026):

| Comprobado | Resultado | Consecuencia |
|---|---|---|
| Regiones de Agent Gateway ([codelab de salida a MCP propios](https://codelabs.developers.google.com/agw-ge-custom-mcp-egress-vpc-registry)) | Gateways de salida con servidores MCP propios solo en `us-central1` y `europe-west1` | `agent_gateway_region = "europe-west1"` (no `europe-west4` como el resto) |
| Permisos de los agentes | No hay roles por servidor: una **política de acceso de IAM v3** (`iap.googleapis.com/resources.egressViaIAP` con condiciones `destination.is_registered`, servidor, método o tool) sobre el principal del agente | La política y el *binding* con un auth provider de Agent Identity necesitan el agente desplegado: **pasan a la 7.G4** (cambio del plan). Hecho en [agent_platform.tf](../infra/terraform/gcp/agent_platform.tf); el *binding* con auth provider no aplica a nuestros servidores ([fase 7](fase-7-agentes.md#7g4--terraform-agent-runtime-agent-identity-y-política-de-acceso-por-tool)) |
| `protocols` en `google_network_services_agent_gateway` | Obsoleto en el provider 8.11 (el codelab aún lo usa) | Se omite; comprobar en la nube que el gateway queda en MCP |
| Apigee delante de un MCP propio ([acceso por tool](https://docs.cloud.google.com/apigee/docs/api-platform/apigee-mcp/manage-mcp-tool-access)) | Proxy normal con `ParsePayload` (`JSON-RPC-2.0`, `MCP`); filtrado de `tools/list` y cuotas por tool solo con `VerifyAPIKey`/`OAuthV2` de Apigee y productos de API | Con nuestros JWT (`VerifyJWT`), la lista de tools va en el propio proxy desde el contrato; los productos de API quedan para partners con claves |
| Bundle en Terraform | `google_apigee_api` exige un zip; `archive_file` añadiría el provider `hashicorp/archive` | Se genera con Python (`genaipocs_mcp.apigee`, con tests) en `.tmp/apigee/`, sin provider nuevo |

### Decisiones y límites de la pasada

- **Sin OBO nativo en GCP**: el gateway firma con `signJwt` (6.G2). Es el patrón que encaja con
  servidores propios; Agent Identity 3LO es para servicios de terceros con consentimiento.
- **Dos gateways gestionados que no compiten**: Apigee para consumidores externos (partners, con
  productos y cuotas) y Agent Gateway para nuestros agentes en Agent Runtime (IAM por tool).
- **Contratos como fuente única**: toolspec de Agent Registry y lista de tools de Apigee salen
  de `contracts/*.json`; cambiar una tool exige `--update` y regenerar, no editar dos listas.
- **Preview fuera del camino crítico**: nada de Agent Gateway en tests ni en la CI; Terraform
  desactivado por defecto y `validate` en la CI.
- **Imagen de los servidores**: `google-auth` no está en la imagen de `mcp-servers` (como
  `azure-identity` para Entra): el gateway en Cloud Run (fase 15) necesitará el extra `gcp`.

<a id="10-paridad-pasada-6p"></a>

## 10. Paridad (pasada 6.P)

**Objetivo:** que las tres nubes gobiernen las tools igual: un **registro** de servidores MCP
(GCP lo tenía desde la 6.G3; faltaban Azure y AWS), una **política por tool y por argumento** en
el gateway y **OAuth saliente** (3LO) para tools que llaman a un tercero en nombre del usuario.
Coste 0: todo con dobles; lo real va a [pendientes](pendientes-cloud.md#fase-6-paridad).

| Subfase | Commit | Qué |
|---|---|---|
| 6.P1 | `f563f0a` | Registro MCP: API Center (Azure) y AWS Agent Registry, generados desde los contratos |
| 6.P2 | `b3e1a7f` | Política por tool y argumento desde una fuente única (Cedar, APIM, Apigee y gateway propio) |
| 6.P3 | `5e39376` | OAuth saliente (3LO): AgentCore Identity, credential manager de APIM, Agent Identity y elicitación por URL |
| Cierre | (este) | Preguntas, pendientes, estado y lecciones |

```mermaid
flowchart LR
  C["contracts/*.json"] -->|"genaipocs_mcp.registry"| AR["AWS Agent Registry"]
  C -->|"Terraform (azapi)"| AC["API Center"]
  C -->|"Terraform (toolspec)"| GR["Agent Registry (GCP)"]
  AR -->|"búsqueda (IAM)"| AG["Agentes y desarrolladores"]
  AC -->|"v0.1/servers y catálogo de Foundry"| AG
  GR -->|"Agent Gateway"| AG
```

### 10.1 Verificación previa (28-11-2026)

| Comprobado | Resultado | Consecuencia |
|---|---|---|
| [AWS Agent Registry](https://aws.amazon.com/about-aws/whats-new/2026/08/aws-agent-registry-generally-available/) | GA desde el 31-08-2026, también en `eu-west-1`; espacio de nombres propio `agent-registry` (el de la preview, `bedrock-agentcore`, dejó de admitirse el 30-10-2026). Gratis hasta 5000 registros | `aws_agentregistry_registry` (provider 6.67), no `aws_bedrockagentcore_registry`. El provider no modela los registros: los crea `boto3` (`agent-registry-control`, 1.43.108) |
| [Registros MCP](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/registry-supported-record-types.html) | Descriptor `mcpServer`: `server.json` del registro oficial de MCP (`2025-12-11`) y tools en `additionalData.tools` (`2025-11-25`). Borrador → pendiente → aprobado; solo los aprobados se encuentran | Mismo patrón que el toolspec de GCP: los contratos son la única fuente |
| [API Center y MCP](https://learn.microsoft.com/en-us/azure/api-center/register-discover-mcp-server) | GA como registro (portal, endpoint `v0.1/servers`, sincronización desde APIM); el [catálogo privado de Foundry](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/private-tool-catalog) que lo consume, en preview. `swedencentral` admitida | Terraform con azapi; Foundry, solo documental |
| ARM de API Center | Última API `2024-06-01-preview`; su enum `ApiKind` no lista `mcp` (`modelAsString`); sin SKU en ARM (nace en Free); azurerm no lo modela | `kind = "mcp"`: la validación de esquema de azapi lo acepta (probado con `terraform test`); que ARM lo acepte se ve en la nube |
| AWS Emulator | `ListRegistries` devuelve `NotImplemented` ("scaffolded") | Sin prueba contra el emulador: `Stubber` de botocore (valida cada petición contra el modelo de la API) y `terraform test` con mocks |
| Contrato de `request_refund` | Solo `order_id` y `reason`: no hay importe | **Cambio del plan**: el ejemplo "reembolso < 200" no cabe en el gateway (el importe está en la BD) y sigue siendo regla de dominio (regla 6). La política de la 6.P2 usa argumentos, scopes y claims |

### 10.2 6.P1 · Registro de servidores MCP en Azure y AWS

```powershell
uv run pytest services/mcp_servers/tests/test_agent_registry.py
terraform -chdir=infra/terraform/aws test ; terraform -chdir=infra/terraform/azure test
# Con nube (pendientes-cloud.md): agent_registry_enabled / api_center_enabled = true y después
uv run python -m genaipocs_mcp.registry --registry-id <agent_registry_id> --url catalog=https://.../mcp [--apply]
```

| Pieza | Qué hace | Dónde |
|---|---|---|
| `genaipocs_mcp.registry` | Un registro `MCP` por servidor: `server.json` con el *remote* Streamable HTTP y las tools del contrato. Sincroniza de forma idempotente (crear, actualizar o sin cambios, comparando el JSON y no el texto), espera a que salga de `CREATING`/`UPDATING` y lo envía a aprobación. Dry-run por defecto | [registry.py](../services/mcp_servers/src/genaipocs_mcp/registry.py) |
| AWS Agent Registry | `aws_agentregistry_registry` con búsqueda por IAM y aprobación manual (`agent_registry_auto_approve` → `APPROVE_ALL`, solo en desarrollo); output `agent_registry_id` | [mcp_gateway.tf](../infra/terraform/aws/mcp_gateway.tf) |
| API Center | Servicio Free, workspace `default`, entorno, y por servidor: API `kind = "mcp"` (tools del contrato en la descripción), versión `0.1.0`, definición Streamable HTTP y despliegue con `<base>/mcp`; *Data Reader* para quien despliega; output `api_center_mcp_registry_url` | [api_center.tf](../infra/terraform/azure/api_center.tf) |
| Tests | Stubber (crear, sin cambios, actualizar y volver a aprobación, fallo de creación) y planes simulados en las dos nubes | [test_agent_registry.py](../services/mcp_servers/tests/test_agent_registry.py), `tests/agent_registry.tftest.hcl`, `tests/api_center.tftest.hcl` |

Decisiones y hallazgos:

- **Aprobar es de una persona.** El script deja el registro pendiente de aprobación; solo los
  aprobados aparecen en las búsquedas de los agentes. Es el control contra el *agent sprawl*: un
  equipo no publica una tool para toda la empresa sin revisión.
- **Sin autodetección.** `auto_detection_configuration` solo admite el ámbito `ORGANIZATION` (AWS
  Organizations) y descubre lo que corre en AgentCore Runtime o Gateway, no servidores en ECS.
- **Los IDs tienen forma.** El Stubber rechazó los IDs inventados del primer test: registro de
  12–16 alfanuméricos y registro de servidor de 12, sin guiones. Un doble que no valida contra el
  modelo de la API habría pasado y fallado en la nube.
- **Tres registros, tres papeles.** Agent Registry de GCP alimenta a Agent Gateway (sin registro
  no hay salida); AWS Agent Registry es un catálogo con búsqueda (también por MCP) y aprobación;
  API Center es inventario de APIs con portal, y su endpoint `v0.1/servers` es el formato del
  registro oficial de MCP que entienden VS Code y GitHub Copilot.

### 10.3 6.P2 · Política por tool y por argumento desde una fuente única

```mermaid
flowchart LR
  P["contracts/policies.json"] -->|"PolicyMiddleware"| B["Gateway propio"]
  P -->|"Cedar (AgentCore Policy)"| A["AgentCore Gateway"]
  P -->|"expresión C#"| Z["APIM"]
  P -->|"ExtractVariables + RaiseFault"| G["Apigee"]
```

```powershell
uv run pytest services/mcp_servers/tests/test_mcp_policies.py services/mcp_servers/tests/test_mcp_servers.py
uv run python -m genaipocs_mcp.policies            # ¿lo generado para Terraform está al día?
uv run python -m genaipocs_mcp.policies --update   # tras cambiar policies.json
terraform -chdir=infra/terraform/aws test ; terraform -chdir=infra/terraform/azure test
terraform -chdir=infra/terraform/aws test -test-directory=tests-emulator   # AWS Emulator arrancado
```

Semántica común (la tabla `CASES` de los tests): **deny por defecto** (lo que no está en la
política no pasa), cada tool exige **el scope de su servidor** y dos reglas de argumento: `max`
(si el argumento viene, como máximo N; si no, vale el defecto del servidor) y `non_empty`. Las
reglas de hoy, más estrictas que el contrato:

| Tool | Contrato | Política | Por qué |
|---|---|---|---|
| `search_events` | `limit` 1–10 | `limit` ≤ 5 | Menos contexto por llamada y freno al *scraping* del catálogo |
| `list_my_orders` | `limit` 1–20 | `limit` ≤ 10 | Lo mismo con los pedidos del cliente |
| `request_refund` | `reason` texto | `reason` no vacío | Un reembolso sin motivo no se pide (la decisión sigue en el dominio) |

| Pieza | Qué hace | Dónde |
|---|---|---|
| Fuente única | Tools permitidas y reglas; se valida contra los contratos (tool y argumento existen, `max` solo en enteros, `non_empty` solo en texto) | [policies.json](../services/mcp_servers/contracts/policies.json), [policies.py](../services/mcp_servers/src/genaipocs_mcp/policies.py) |
| Gateway propio | `PolicyMiddleware`: deniega con un error de tool que llega al modelo ("Denegado por la política del gateway: ...") y una línea `mcp_policy_denied` en el log | [gateway.py](../services/mcp_servers/src/genaipocs_mcp/gateway.py) |
| AgentCore Policy | Un `permit` de Cedar por tool (`principal.getTag("scope")`, `context.input.*`); engine asociado al gateway en `LOG_ONLY` (`mcp_policy_mode` → `ENFORCE`), `FAIL_ON_ANY_FINDINGS` y los permisos `AuthorizeAction`, `PartiallyAuthorizeActions` y `GetPolicyEngine` en el rol del gateway | [mcp_gateway.tf](../infra/terraform/aws/mcp_gateway.tf), `generated/mcp_policies.json` |
| APIM | Fragmento por servidor tras `validate-jwt`: lee el JSON-RPC y responde 403 con un error JSON-RPC (`-32001`) antes del backend | [mcp_gateway.tf](../infra/terraform/azure/mcp_gateway.tf), `generated/mcp_tool_policies.json` |
| Apigee | `ExtractVariables` (JSONPath de los argumentos con regla) y `RaiseFault-PolicyDenied` con la condición | [apigee.py](../services/mcp_servers/src/genaipocs_mcp/apigee.py) |

Resultado en local (gateway y servidores en Docker, `MCP__AUTH=jwt`, sin API ni LLM):

| Llamada | Respuesta del gateway |
|---|---|
| `search_events` con `limit` 8 | ❌ "Denegado por la política del gateway: search_events: limit como máximo 5" |
| `request_refund` con `reason` vacío | ❌ "... request_refund: reason no puede estar vacío" |
| `list_my_orders` con `limit` 11 | ❌ "... list_my_orders: limit como máximo 10" |

Decisiones y hallazgos:

- **JSON propio y no Cedar como fuente** (decisión de Sergio): Cedar solo existe en AWS y no hay
  intérprete en el repo (`cedarpy` sería una dependencia nueva). El JSON se traduce a los cuatro;
  la contrapartida es que el Cedar y el C# se comprueban por estructura y su validación real va a
  [pendientes](pendientes-cloud.md#fase-6-paridad).
- **Scopes como palabra, no como subcadena**: `like "*refunds:write*"` (el ejemplo de la
  documentación) aceptaría `refunds:writeall`; el Cedar generado compara la palabra completa.
- **Identity Platform no lleva scopes** (6.G2): el test del gateway de GCP falló al activar la
  política. Con `MCP__GATEWAY_AUTH__REQUIRE_SCOPES=false` el middleware no comprueba scopes (los
  decide el propio gateway) y aplica el resto de reglas.
- **La política no ahorra el token exchange**: `ProxyProvider` de FastMCP resuelve la tool listando
  los tres servidores (con sus tokens) antes del middleware. Corta antes del `tools/call`, que es lo
  que importa; el test lo comprueba por el mensaje, no por el número de intercambios.
- **Los contratos van dentro del wheel** (`force-include` → `genaipocs_mcp/contracts_data`): la
  imagen no lleva el repo y el gateway en Docker habría fallado al cargar la política.
- **AWS Emulator**: crea el policy engine y el gateway con `policy_engine_configuration` (probado en
  `tests-emulator`); las policies se prueban con mocks porque necesitan targets.
- **Semantic Governance Policies (GCP)** quedan como contraste: deciden con un juez LLM y en
  lenguaje natural (preview). Sirven para la intención ("¿intenta un fraude?"), no para reglas
  deterministas como estas (regla 6).

### 10.4 6.P3 · OAuth saliente (3LO): tools que llaman a un tercero en nombre del cliente

**Qué cambia frente a la 6.4.** El token exchange (OBO) sirve para **nuestros** servidores: confían
en nuestro IdP y el gateway emite un token por servidor. Un **tercero** (aquí, el programa de puntos
de un organizador partner) tiene su propio IdP y sus propios usuarios: el cliente tiene que
**autorizar a Genaipocs una vez** en la web del partner (authorization code + PKCE) y el gateway
guarda ese token. Es la delegación por consentimiento ("3LO", *three-legged OAuth*): cliente,
Genaipocs y partner.

```mermaid
sequenceDiagram
    participant A as Agente (cliente MCP)
    participant GW as Gateway
    participant U as Cliente (navegador)
    participant P as Partner
    A->>GW: tools/call get_partner_points
    GW-->>A: InputRequiredResult (elicitación por URL)
    A->>U: "vincula tu cuenta" + URL del gateway
    U->>GW: abre la URL
    GW-->>U: 302 al partner (state + reto PKCE)
    U->>P: autoriza
    P-->>U: 302 al callback del gateway con el código
    U->>GW: callback
    GW->>P: código + code_verifier
    P-->>GW: token del cliente (al almacén de tokens)
    A->>GW: repite tools/call
    GW->>P: API con el token del cliente
    GW-->>A: puntos
```

```powershell
uv run pytest services/mcp_servers/tests/test_partner_oauth.py
terraform -chdir=infra/terraform/aws test ; terraform -chdir=infra/terraform/azure test ; terraform -chdir=infra/terraform/gcp test
# En local por HTTP (sin LLM): partner simulado + gateway con MCP__PARTNER__ENABLED=true
uv run python -m genaipocs_mcp partner-sim     # 8110
$env:MCP__AUTH="jwt"; $env:MCP__PARTNER__ENABLED="true"; uv run python -m genaipocs_mcp gateway
```

| Pieza | Qué hace | Dónde |
|---|---|---|
| Partner simulado | IdP propio (authorization code, PKCE S256 obligatorio, código de un solo uso, `redirect_uri` registrado) y `GET /v1/me/points`. Solo local | [partner_sim.py](../services/mcp_servers/src/genaipocs_mcp/partner_sim.py) |
| `get_partner_points` | Tool del propio gateway (como un target OpenAPI de AgentCore). Sin token del cliente devuelve un `InputRequiredResult` con una **elicitación por URL**; si el cliente rechaza, error (sin bucle); si el partner responde 401, borra el token y vuelve a pedirlo | [third_party.py](../services/mcp_servers/src/genaipocs_mcp/third_party.py) |
| `TokenVault` | Puerto del almacén de tokens por (cliente, proveedor); en local, en memoria | [third_party.py](../services/mcp_servers/src/genaipocs_mcp/third_party.py) |
| Rutas del flujo | `/oauth/partner/authorize/<id>` (redirige al partner; caduca) y `/oauth/partner/callback` (código → token) | [third_party.py](../services/mcp_servers/src/genaipocs_mcp/third_party.py) |
| Configuración | `MCP__PARTNER__*` (`ENABLED`, URLs, cliente, `PUBLIC_URL`); `SecretStr` para el secreto | `McpPartnerSettings` en [config.py](../packages/genaipocs_core/src/genaipocs_core/config.py) |
| Contratos | `partner.json` (la tool) y `partner_openapi.json` (la API del partner, la usan AgentCore y APIM); un test los ata entre sí y al simulador. En la política, sin scope | [contracts/](../services/mcp_servers/contracts/) |
| AWS | Credential provider `CustomOauth2` del partner y target OpenAPI del gateway con `grant_type = AUTHORIZATION_CODE` y `default_return_url`; su `permit` de Cedar | [partner_oauth.tf](../infra/terraform/aws/partner_oauth.tf) |
| Azure | Authorization provider `oauth2pkce` del credential manager (secreto en `sensitive_body`) y la API REST del partner con `get-authorization-context` por `oid` del cliente | [partner_oauth.tf](../infra/terraform/azure/partner_oauth.tf) |
| GCP | Auth provider `three_legged_oauth` con PKCE, la API del partner como endpoint `HTTP_JSON` en Agent Registry y el binding agente → endpoint | [partner_oauth.tf](../infra/terraform/gcp/partner_oauth.tf) |

Resultado en local por HTTP (gateway y partner como procesos, servidores MCP en Docker, sin LLM):

| Paso | Resultado |
|---|---|
| `tools/list` | 7 tools: las 6 de los servidores + `get_partner_points` |
| 1ª llamada | `InputRequiredResult` → URL `http://127.0.0.1:8100/oauth/partner/authorize/<id>` → 302 al partner → consentimiento (200) → callback (200, `partner_linked` en el log) → reintento automático: `{"member_id": "mem_0001", "points": 1250, "tier": "gold"}` |
| 2ª llamada | Los mismos puntos sin pedir nada (token en el almacén) |

Decisiones y hallazgos:

- **El `-32042` ya no es el camino.** El SDK `mcp` 2.1.1 marca el error "URL elicitation
  required" como eliminado en el protocolo **2026-07-28**; su sustituto es un resultado
  `InputRequiredResult` (SEP-2322): la tool devuelve "me falta esto", el cliente lo completa y
  repite la llamada. Además, FastMCP 4.1 convierte en error de tool cualquier excepción MCP que
  salga de una tool, así que el código `-32042` no llegaría al cliente. Se usa el patrón *guard*
  de FastMCP, que funciona sin estado en el servidor.
- **La URL es del gateway, no del partner**: corta, sin el `state` y con caducidad
  (`AUTHORIZATION_TTL_S`). El `state` y el `code_verifier` se quedan en el servidor, atados al
  cliente que pidió la tool.
- **Riesgo conocido (phishing de la URL)**: si otro cliente abre el enlace, vincularía *su*
  cuenta del partner a quien lo pidió. La especificación exige que el servidor compruebe que quien
  completa la URL es el mismo usuario; en local no hay sesión de navegador que lo permita. En la
  nube, la página de inicio debe pedir el login de Genaipocs (fase 13/14).
- **Sin scope propio en la política**: la tool del partner la protege el consentimiento; el
  `permit` de Cedar no tiene `when`.
- **El almacén en memoria se pierde al reiniciar** (el cliente vuelve a autorizar). En la nube lo
  guardan AgentCore Identity, el credential manager o Agent Identity, cifrado y por usuario.
- **Azure no es simétrico**: el credential manager inyecta el token en una API REST de APIM, pero
  exponer esa API como tools MCP no está en la API pública de ARM (se hace en el portal) y la
  conexión por usuario se crea con un enlace de login de APIM, no con una elicitación MCP.
- **AWS y GCP necesitan datos del despliegue**: la URL de vuelta tiene que estar en la workload
  identity del gateway (AgentCore) y el binding de Agent Registry usa las URN del agente y del
  endpoint, que solo existen tras desplegar. Van a [pendientes](pendientes-cloud.md#fase-6-paridad).
- **Arreglo de paso**: `python -m genaipocs_mcp.contracts --update` escribía los contratos con CRLF
  en Windows; ahora, LF.

## 11. Preguntas y respuestas

Las preguntas técnicas y de negocio/stakeholders de esta fase, con sus respuestas modelo, están en
[preguntas y respuestas · fase 6](preguntas-y-respuestas.md#fase-6).
