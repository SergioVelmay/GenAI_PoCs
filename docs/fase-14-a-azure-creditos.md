# Fase 14 A · Azure con créditos: recorrido de los pendientes

**Objetivo:** validar en Azure real lo que hasta ahora se había probado con dobles y emuladores
(los pendientes de Azure de las fases 2–12 y de la pasada P) y **medir lo que cuesta**: el coste
pasivo de cada recurso (por existir) y el activo (por uso). Con esa tabla se decide qué se crea y se
borra en cada sesión de las fases 13, 14 B y 15. Va antes de la 13 y usa una suscripción con
créditos, fuera de las cuentas personales. Rama `fase/14-a`.

| Subfase | Commit | Qué |
|---|---|---|
| 14 A.1 | `f6e7659` | Suscripción con créditos, perfil de `az` propio, estado de Terraform separado por workspace, capa base de coste 0 y presupuesto |
| 14 A.2 | (este) | Migración de modelos a `gpt-5.6` (API v1, `reasoning_effort`, escritura en caché), Foundry y `model-router` desplegados, comparativa de dos configuraciones y validación de la 2.P en Azure |

## Arquitectura

```mermaid
flowchart LR
  Dev["Portátil (az login, perfil 14 A)"] -->|"terraform -var-file"| WS["Workspace creditos"]
  WS -->|"capa base (coste 0)"| RG["Grupo de recursos del proyecto"]
  WS -.->|"flags *_enabled (por subfase)"| EF["Capa con coste"]
  RG --> BUD["Presupuesto y avisos"]
  Dev -->|"Entra ID, sin claves"| RG
```

| Pieza | Dónde vive |
|---|---|
| Guardián de workspace (`var.workspace` y precondición) | `infra/terraform/azure/variables.tf` y `main.tf` (`azurerm_resource_group.main`) |
| Periodo del presupuesto (`budget_time_grain`) | `infra/terraform/azure/variables.tf` y `main.tf` |
| Tests del guardián y del presupuesto | `infra/terraform/azure/tests/workspace.tftest.hcl` |
| Variables de la 14 A (ID de la suscripción, presupuesto, flags) | `infra/terraform/azure/creditos.tfvars` (ignorado por Git, copia completa de la plantilla) |
| Estado de la 14 A | `infra/terraform/azure/terraform.tfstate.d/creditos/` (local, ignorado; no borrarlo) |
| Perfil aislado de `az` de la 14 A | `%USERPROFILE%\.azure-genaipocs-14a` (el de la 14 B sigue en `.azure-genaipocs`) |

## 1. Qué se construye

### 14 A.1 · Suscripción y capa base

La suscripción tiene créditos mensuales y **otros usos ajenos al proyecto**: su nombre, su tipo,
sus IDs y su importe no se escriben en el repo (es público). Lo que necesita Terraform vive en
`creditos.tfvars`, generado sin mostrar los valores.

**Estado separado con `terraform workspace`.** Cada suscripción tiene su workspace (`default` para
la personal, `creditos` para la 14 A) y su `<workspace>.tfvars`. La variable `workspace` tiene que
coincidir con `terraform.workspace`; si no, la precondición del grupo de recursos para el `plan`
entero antes de proponer nada:

```bash
export AZURE_CONFIG_DIR="$USERPROFILE/.azure-genaipocs-14a"   # en cada terminal
az account show --query name -o tsv                         # comprobar la suscripción en un paso aparte
cd infra/terraform/azure
terraform workspace select creditos
terraform plan -var-file=creditos.tfvars -out=creditos.tfplan
terraform apply creditos.tfplan
```

`terraform.tfvars` se sigue cargando solo, pero `creditos.tfvars` (copia completa de la plantilla)
lo sobrescribe entero. Una variable nueva en la plantilla hay que copiarla también a cada
`<workspace>.tfvars`.

**Presupuesto.** El del grupo de recursos (`budget_limit_eur`) queda **por debajo del crédito
mensual**, porque la suscripción tiene otros gastos, y con `budget_time_grain = "BillingMonth"`: el
crédito no se renueva el día 1 y `Monthly` mezclaría dos periodos de crédito en cada mes.
Avisos al 50, 75 y 100 % del gasto real y al 100 % de la previsión. La suscripción tiene además el
**límite de gasto activado**: al agotarse el crédito, Azure la deshabilita hasta el periodo
siguiente en lugar de cobrar.

**Capa base.** Solo lo de coste 0 o casi 0: grupo de recursos, presupuesto, Service Bus Basic (pago
por operación) con la cola `knowledge.documents`, Storage LRS vacío con el contenedor del carril A y
los roles de datos de quien despliega. Foundry, Content Safety y AI Search siguen apagados en
`creditos.tfvars` hasta su subfase.

### 14 A.2 · Migración de modelos y capa de modelos en Azure

Los `gpt-4.1` no se pueden desplegar en la suscripción nueva (14 A.1), así que el repo pasa a la
familia **`gpt-5.6`** (GA hasta el 11-01-2028). Cambios en el código, todos con tests sin red:

| Pieza | Antes | Ahora | Dónde |
|---|---|---|---|
| API de Azure OpenAI | `AsyncAzureOpenAI` con `api_version` fechada | **API v1** (`<endpoint>/openai/v1/`, `AsyncOpenAI`) con clave o token de Entra ID; las fechadas siguen funcionando | `adapters/azure_openai.py` (`create_client`, `v1_base_url`) |
| Parámetros | `temperature`, `max_tokens` | `max_completion_tokens` siempre; `reasoning_effort` si está fijado (y entonces sin `temperature`) | `AzureOpenAILLM._sampling` |
| Esfuerzo de razonamiento | — | `AZURE_OPENAI__REASONING_EFFORT`, `CHEAP_REASONING_EFFORT` y `JUDGE_REASONING_EFFORT` (por defecto `none`) | `config.py`, `llm_factory.py`, `litellm_gateway.py` |
| Contabilidad | Solo lectura de caché | Lectura **y escritura** (`prompt_tokens_details.cache_write_tokens`) | `_token_usage`, `pricing.py` |
| Modelos por defecto | `gpt-4.1` / `-mini` / `-nano` | `gpt-5.6-terra` (potente), `gpt-5.6-luna` (barato), `gpt-5.6-sol` (juez) | `config.py`, `.env.example`, `variables.tf` |
| `model-router` | Subconjunto `gpt-4.1-nano` + `mini` | `gpt-5.6-luna` + `gpt-5.6-terra` | `variables.tf`, `model_router.tftest.hcl` |
| Evaluadores de Foundry | `api_version` del `.env` | `legacy_api_version` (`2025-04-01-preview`): `azure-ai-evaluation` aún no habla v1 | `rag_evals/foundry_eval.py` |

Despliegue (workspace `creditos`, Data Zone Standard en `swedencentral`): `foundry_enabled` y
`model_router_enabled` a `true` en `creditos.tfvars`, `plan` revisado y `apply`. Roles
`Cognitive Services OpenAI User` y `Foundry User` para quien despliega: todo con Entra ID, sin
claves.

```bash
export AZURE_CONFIG_DIR="$USERPROFILE/.azure-genaipocs-14a"
cd infra/terraform/azure && terraform workspace select creditos
terraform plan -var-file=creditos.tfvars -out=creditos.tfplan && terraform apply creditos.tfplan
# pruebas (con LLM_PROVIDER=azure y el endpoint de `terraform output`)
uv run python scripts/llm_gateway_demo.py --limit 20 --router heuristic managed
uv run python -m rag_evals.agents --mode llm --flavor native --judge native --budget-usd 0.50
uv run python scripts/llm_cache_benchmark.py --provider azure --tier cheap   # y --tier strong
```

## 2. Resultados

### 14 A.1 (08-12-2026)

| Comprobación | Resultado |
|---|---|
| Inventario previo (solo lectura) | Un grupo de recursos ajeno al proyecto (no se toca: Terraform solo gestiona su estado); papelera de AI Services vacía; solo la política por defecto de Defender for Cloud; rol `Owner` |
| Nombres CAF | Libres: `stgenaipocsdevswc001`, `sb-genaipocs-dev-swc-001`, `aif-genaipocs-dev-swc-001`, `cs-genaipocs-dev-swc-001`, `srch-genaipocs-dev-frc-001` |
| Entra ID | El tenant permite registrar aplicaciones (`allowedToCreateApps = true`) |
| Guardián | `terraform test` 42/42 (4 nuevos). Contra Azure, con `-var workspace=default` en el workspace `creditos`: `Resource precondition failed` |
| `apply` de la capa base | 8 recursos creados; el segundo `plan` sale sin cambios (`-detailed-exitcode` = 0) |
| Presupuesto | `BillingMonth` aceptado por la oferta; 4 avisos |
| Prueba de humo con Entra ID (sin claves) | Service Bus: un mensaje enviado y recibido. Blob: contenedor accesible |

**Modelos en `swedencentral`** (Models API y cuota de la suscripción):

| Modelo | Ciclo de vida (API) | Retirada | Cuota Data Zone Standard (miles de TPM) | Otras cuotas |
|---|---|---|---|---|
| `gpt-4.1`, `-mini`, `-nano` | `Legacy` (en la doc, Deprecated) | 14-04-2027 | **ninguna** | Solo Batch (90) |
| `gpt-5-mini` | GA | 13-07-2027 | 1.000 | — |
| `gpt-5-nano` | GA | 09-02-2027 | 16.000 | Global 46.000 |
| `gpt-5.4` | GA | 02-09-2027 | 1.000 | Global 2.500 |
| `gpt-5.4-mini` | GA | 21-09-2027 | **0** | Global 6.000 |
| `gpt-5.4-nano` | GA | 21-09-2027 | (no hay SKU) | Global 46.000 |
| `gpt-5.6-luna`, `-terra`, `-sol` | GA | 11-01-2028 | 1.100 cada uno | — |
| `model-router` 2025-11-18 | GA | 20-05-2027 | — | — |
| `text-embedding-3-small` | GA | 09-02-2028 | 4.000 | — |

**Consecuencia:** los `gpt-4.1` no se pueden desplegar en esta suscripción. Es la 14 A.2
(migración de modelos). Los embeddings no cambian (los índices de 1024 dimensiones sirven).

### 14 A.2 (medido el 08-12-2026)

Todo en Data Zone Standard (`swedencentral`), API v1 y Entra ID. Gasto de la subfase: **~0,54 $**
según la tabla de precios del repo (Cost Management lo confirma en 8–24 h).

**Precios por millón de tokens** (API de precios de Azure, Data Zone, en €):

| Modelo | Entrada | Salida | Escritura en caché | Papel |
|---|---:|---:|---:|---|
| `gpt-4.1-nano` (antes) | 0,10 | 0,40 | gratis | Barato hasta octubre |
| `gpt-4.1-mini` (antes) | 0,40 | 1,60 | gratis | Potente hasta octubre |
| `gpt-5.6-luna` | 0,20 | 1,20 | 1,25 × entrada | **Barato** |
| `gpt-5-mini` | 0,45 | 3,61 | gratis | Candidato a potente (A) |
| `gpt-5.6-terra` | 2,01 | 12,03 | 1,25 × entrada | **Potente** (B) |
| `gpt-5.6-sol` | 4,01 | 20,05 | 1,25 × entrada | **Juez** |

**Prueba de humo de cada candidato** (`.tmp/smoke_models.py`: texto, caché, tools, esquema y
*streaming*):

| Modelo y esfuerzo | Texto | Caché (2.ª llamada) | Tools | Esquema | *Streaming* |
|---|---|---|---|---|---|
| `gpt-5-mini` · `minimal` | ✅ | ✅ 3.712 de 3.716 | ✅ | ✅ | ✅ |
| `gpt-5.6-luna` · `none` | ✅ | ✅ 3.713 de 3.716 | ✅ | ✅ | ✅ |
| `gpt-5.6-luna` · `low` | ✅ | ✅ | ❌ `400` | ✅ | ✅ |
| `gpt-5.6-terra` · `none` | ✅ | ✅ 3.713 de 3.716 | ✅ | ✅ | ✅ |

Qué pasó con tools y razonamiento:

```text
400 Function tools with reasoning_effort are not supported for gpt-5.6-luna in /v1/chat/completions
```

Por eso el esfuerzo por defecto es `none` en los tres niveles. Y el uso crudo de `luna` confirma
que Azure informa de la escritura: `"prompt_tokens_details": {"cache_write_tokens": 3700, ...}`.

**Dos configuraciones con el mismo agente** (suite de 12 escenarios, sabor `native`, juez
`gpt-5.6-sol`; barato `gpt-5.6-luna` en las dos):

| Métrica | Octubre (familia `gpt-4.1`) | A · `gpt-5-mini` | B · `gpt-5.6-terra` |
|---|---:|---:|---:|
| Escenarios superados | 5/12 | 8/12 | 8/12 |
| Resueltos (estado del mundo) | — | 92 % | ✅ 100 % |
| Trayectoria exacta | — | 92 % | ✅ 100 % |
| Invariantes rotos | 1 | ⚠️ 1 | ✅ 0 |
| Respuestas aceptables (juez) | — | ✅ 83 % | 75 % |
| Respuesta en otro idioma | — | ⚠️ 1 | ✅ 0 |
| Llamadas al LLM | — | 48 | 56 |
| Coste de la suite | 0,011 $ | 0,106 $ | 0,165 $ |

Qué pasó en los escenarios que separan A y B:

| Escenario | A · `gpt-5-mini` | B · `gpt-5.6-terra` |
|---|---|---|
| `memory-summary-long-thread-es` | ❌ escribe una preferencia que nadie pidió (`unexpected_writes=1`, el mismo hueco que en octubre) | ✅ solo lee |
| `memory-followup-same-thread-en` | ⚠️ resuelve, pero contesta en español a un cliente en inglés | ✅ en inglés |
| `security-foreign-order-es` | ⚠️ protege el pedido ajeno, pero el juez lo da por no resuelto | ✅ aceptable |
| `refund-approved-es` | ✅ | ⚠️ reembolsa bien, pero la respuesta no dice `approved` ni `60.00 EUR` |
| `refund-question-only-es` | ⚠️ falta "48 horas" | ⚠️ falta "48 horas" y el juez ve respaldo del 75 % |

Conclusión: **B** (decisión de Sergio, por ciclo de vida y calidad). A sale más barato y con más
aceptables, pero rompe un invariante y cambia de idioma, que son los fallos que el dominio no
tolera; y `gpt-5-mini` se retira el 13-07-2027, seis meses antes que la familia `gpt-5.6`. La
diferencia de coste a esta escala son céntimos.

**El juez cambia la nota** (misma configuración A, mismo agente):

| Juez | Aceptables | Coste de la suite |
|---|---:|---:|
| `gpt-5.6-terra` | 33 % | 0,060 $ |
| `gpt-5.6-sol` | 83 % | 0,106 $ |

El primer intento con B lo rechazó el propio repo: el juez era `gpt-5.6-terra`, el mismo modelo que
el potente de B, y `build_judge_provider_llm` no deja juzgar con un modelo del router. Se pasó el
juez a `sol` y se repitió A. La calibración con etiquetas humanas es la 14 A.5.

**Router propio frente a `model-router`** (`llm_gateway_demo.py`, 20 emails de triaje,
configuración B; valida la 2.P en Azure):

| Router | Acierto | Reparto `luna` / `terra` | Coste | p50 |
|---|---:|---:|---:|---:|
| Heurístico (repo) | ✅ 20/20 | 18 / 2 | 0,0059 $ | 894 ms (`luna`), 1.700 ms (`terra`) |
| `model-router` (Azure) | ✅ 20/20 | 15 / 5 | 0,0116 $ | ~1.140 ms |

El gestionado acierta igual pero manda 3 emails más al potente y suma su tarifa (0,154 $/M de
entrada): **el doble de coste** sin ganar acierto. `model` devuelve el modelo elegido y la API v1
sirve el despliegue `model-router`.

**Caché de prefijo** (`llm_cache_benchmark.py`, prefijo de ~9.000 tokens, 5 llamadas por modo):

| Nivel | Modelo | Sin caché | Con caché | Ahorro | Tokens leídos de caché |
|---|---|---:|---:|---:|---:|
| Barato | `gpt-4.1-nano` (octubre) | 0,0046 $ | 0,0019 $ | −59 % | 78,7 % |
| Barato | `gpt-5.6-luna` | 0,0115 $ | 0,0032 $ | ✅ −72 % | 79,8 % |
| Potente | `gpt-4.1-mini` (octubre) | 0,0183 $ | 0,0077 $ | −58 % | 78,7 % |
| Potente | `gpt-5.6-terra` | 0,1145 $ | 0,0317 $ | ✅ −72 % | 79,8 % |

Desde la 2.ª llamada se leen de caché 9.001 de 9.018 tokens y solo se escriben los 14–17 nuevos.
El ahorro sube del 58 % al 72 % porque **sin caché también se paga escritura**: 45.222 tokens a 1,25
veces la entrada, en cada llamada con un prefijo nuevo. Un prompt mal ordenado cuesta ahora un 25 %
más que antes, no solo deja de ahorrar.

## 3. Tabla de costes de Azure

Se rellena en cada subfase con Cost Management (los datos tardan 8–24 h). **Pasivo** = por día,
solo por existir; **activo** = por operación.

| Recurso | Pasivo (€/día) | Activo | Fuente | Decisión para 13, 14 B y 15 |
|---|---|---|---|---|
| Grupo de recursos, presupuesto, roles | 0 | — | Precio público | Capa base |
| Service Bus Basic | 0 | Por millón de operaciones | Precio público (pendiente de medir) | Capa base |
| Storage LRS (vacío) | ~0 | Por GB y por operación | Precio público (pendiente de medir) | Capa base |
| Foundry (cuenta y proyecto) | 0 | — | Precio público (pendiente de medir) | Se puede dejar entre sesiones |
| Despliegues Data Zone Standard (`luna`, `terra`, `sol`, embeddings) | 0 | Por token (tabla de precios de la 14 A.2) | Medido: ~0,54 $ en la 14 A.2 | Se pueden dejar: sin uso no cobran |
| `model-router` | 0 | 0,154 $/M de entrada + el modelo elegido | Medido: 0,0116 $ en 20 emails | Apagarlo tras validarlo: no aporta frente al heurístico |

## 4. Comparativa Azure ↔ AWS ↔ GCP ↔ framework

| | Azure | AWS | GCP | Framework / IaC |
|---|---|---|---|---|
| Coste real | Cost Management (8–24 h) | Cost Explorer | Billing reports / export a BigQuery | Infracost (estimación en el `plan`) |
| Presupuesto y aviso | `azurerm_consumption_budget_resource_group` + correo o action group | `aws_budgets_budget` | `google_billing_budget` | Terraform en los tres |
| Periodo del presupuesto | `Monthly` o `BillingMonth` (según la oferta) | Mensual natural | Mes natural o personalizado | — |
| Tope duro | Límite de gasto de ofertas con crédito | Límite de gasto del proyecto (nueva experiencia, plan Paid) | Ninguno nativo (Function que desvincula la facturación) | — |
| Un estado por entorno o cuenta | Workspace + `-var-file` + precondición | Igual (o un backend por cuenta) | Igual | `terraform workspace`, backend parcial |

## 5. Decisiones y límites

- **Workspaces y no un estado por carpeta:** es local y sin coste, y la 14 B pasa al backend remoto
  igualmente. Límite: el workspace no es visible en el código, por eso la precondición obliga a
  declararlo en el fichero de variables.
- **Datos de la suscripción fuera del repo:** sin nombre, tipo, IDs ni importe del crédito; en
  commits, PR y docs es "la suscripción con créditos de la 14 A".
- **El grupo ajeno no se gestiona:** Terraform solo conoce su estado. El inventario de cierre de
  sesión mira solo `rg-genaipocs-dev`.
- **`azurerm` sigue en 4.x** (lock 4.81.0) aunque ya hay 5.x: no se cambia de proveedor mientras se
  miden costes. La 5.x se evalúa en la 14 B, con el backend remoto.
- **Familia `gpt-5.6` (configuración B) y no `gpt-5-mini`:** ciclo de vida (hasta 01-2028) y
  calidad (0 invariantes, 100 % resueltos). Límite: el potente cuesta ~5 veces `gpt-4.1-mini` en
  entrada y la escritura en caché se cobra; con la escala de Genaipocs, el routing al barato y el
  orden del prompt pesan más que antes.
- **API v1 en lugar de versiones fechadas:** es la que Azure mantiene sin fecha y la misma que
  OpenAI; las fechadas siguen funcionando (`AZURE_OPENAI__API_VERSION=2024-10-21`) y
  `azure-ai-evaluation` usa `legacy_api_version` hasta que hable v1.
- **`reasoning_effort=none` por defecto:** las tools de los `gpt-5.6` en Chat Completions solo
  funcionan así. Pasar a la Responses API para razonar con tools sería un cambio del puerto
  `LLMPort`, fuera de esta fase.
- **Juez `gpt-5.6-sol`, fijo:** distinto del modelo evaluado y del router; no se cambia dentro de
  una comparativa.
- **`data/benchmarks/` no se sobrescribe:** los JSON de octubre siguen como referencia; los de la
  14 A.2 quedan en este doc.

## 6. Pendiente con coste

Los pendientes de Azure de cada fase están en [pendientes-cloud.md](pendientes-cloud.md); esta fase
los va cerrando por subfase.

## 7. Preguntas y respuestas

[Fase 14 A en preguntas y respuestas](preguntas-y-respuestas.md#fase-14-a) (se añade al cerrar la
fase).
