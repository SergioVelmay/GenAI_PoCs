# Fase 13 · Despliegue en AWS (nube principal de Genaipocs)

**Objetivo:** llevar Genaipocs a AWS con IaC y CI/CD en dos capas
([checkpoint S→13](fase-13-s-checkpoint.md#presupuesto)): una **capa base sin coste persistente**
(1 € por periodo de facturación, en bruto) y una **capa efímera** que se crea, se prueba y se
destruye en la sesión (31 € al mes del crédito del plan Free, recalculado en la 13.2). Sesión propia en el worktree
`../GenAI_PoCs-13`, rama `fase/13`; la coordinación con la 14 B y la 15, en la sesión coordinadora.

| Subfase | Commit | Qué |
|---|---|---|
| 13.1 | `9334a2a` | Región `eu-north-1` (cambio del plan), Terraform con `aws login`, backend S3 con bloqueo nativo, presupuestos en bruto de la capa base y del total, y actividad de crédito del presupuesto |
| 13.2 | `37de146` | OIDC de GitHub Actions con un rol de plan y otro de apply, workflow `terraform-aws.yml` (plan en las PR y apply aprobado en el environment `aws-apply`) y presupuesto `monthly` a 32 € |
| 13.3 | `679d441` (+ `9a3ece1`, `92a6790`, `b696005`) | Barrido de AWS: módulo `cloud_sweeper/aws.py`, Lambda en zip lanzada cada hora por EventBridge Scheduler y por los avisos del presupuesto `monthly` (SNS), rol que solo borra `layer = ephemeral`, y etiquetas efímeras en Aurora y MSK |
| 13.4 | `f363eea`, `601287e`, `4509996`, `20bd6a0` (+ RAG en la nube) | Modelos de Bedrock: Claude 5 soportado en el código, y en la cuenta (plan Free, sin Marketplace) Nova 2 Lite de `strong` y gpt-oss-120b de juez, con prueba real; carriles A (KB) y B (S3 Vectors) ingeridos y evaluados con el corpus completo; checkpointer de LangGraph en DynamoDB (`bc8fcf0`) |
| 13.5 | `3d19df7`, `a8bbcec`, `d1bf055` | X-Ray Transaction Search en Terraform y collector de AWS probado contra la cuenta: trazas contadas span a span, contadores y alarma de coste corregidos, y coste por caso |
| 13.6 | `bd5994c`, `a04a333`, `65301a5` | Aurora con pgvector en configuración exprés (la que admite el plan Free): RAG con la misma calidad que en Azure, pausa a 0 ACU, conexiones largas, coste y borrado |

## Arquitectura

```mermaid
flowchart LR
  Dev["Portátil (aws login, perfil genaipocs)"] -->|"terraform apply (estado local)"| BS["aws-bootstrap"]
  BS --> ST["Bucket S3 del estado (versionado, solo TLS)"]
  Dev -->|"terraform plan / apply"| AWS["Módulo aws"]
  AWS -->|"estado + .tflock"| ST
  AWS --> BASE["Capa base: layer = base"]
  BASE --> BUD["Presupuesto en bruto: monthly 32 €"]
  BASE --> PAY["SQS, S3 Vectors y Knowledge Base (pago por uso)"]
  AWS -.->|"flags *_enabled (13.3 en adelante)"| EF["Capa efímera: layer = ephemeral + expires_on"]
  GH["GitHub Actions (terraform-aws.yml)"] -->|"OIDC: rol de plan (PR) o de apply (aws-apply)"| AWS
  BS --> OIDC["Proveedor OIDC y roles de la CI"]
  SCH["EventBridge Scheduler (cada hora)"] --> SW["Lambda del barrido"]
  BUD -->|"aviso real (SNS)"| SW
  SW -.->|"borra solo layer = ephemeral"| EF
```

| Pieza | Dónde vive |
|---|---|
| Bucket del estado remoto (estado propio, local) | `infra/terraform/aws-bootstrap` (test: `tests/bootstrap.tftest.hcl`) |
| Backend S3 con configuración parcial | `infra/terraform/aws/versions.tf` y `backend.s3.tfbackend` (ignorado; plantilla `.example`) |
| Presupuesto | `infra/terraform/aws/main.tf` (`aws_budgets_budget.this`; test: `tests/budgets.tftest.hcl`) |
| Variables personales (perfil, correo de las alertas) | `infra/terraform/aws/terraform.tfvars` (ignorado; plantilla `terraform.tfvars.example`) |
| OIDC de GitHub y roles de plan y apply | `infra/terraform/aws-bootstrap/github_oidc.tf` (test: `tests/bootstrap.tftest.hcl`) |
| Workflow de plan y apply | `.github/workflows/terraform-aws.yml` y `infra/terraform/aws/ci/plan_summary.py` (test: `evals/tests/test_terraform_plan_summary.py`) |
| Barrido de AWS (adaptador, Lambda, horario y SNS) | `services/cloud_sweeper/src/cloud_sweeper/aws.py`, `build_lambda.py` e `infra/terraform/aws/sweeper.tf` (tests: `test_sweeper_aws.py` y `tests/sweeper.tftest.hcl`) |
| Región por defecto | `infra/terraform/aws/variables.tf`, `genaipocs_core/config.py`, `orchestrator/settings.py` y `.env.example` |

## 1. Qué se construye

### 13.1 · Región, credenciales, presupuestos y backend

**Región `eu-north-1` (cambio del plan).** La cuenta es de la nueva experiencia de AWS: un proyecto
con una sola región, la asignada al país. Activar las funciones avanzadas (Organizations e Identity
Center) es irreversible y no aporta nada a una cuenta de aprendizaje, así que el repo pasa de
`eu-west-1` a `eu-north-1`: valores por defecto de la configuración, `.env.example`, variable de
Terraform y tests que daban la región por hecha. El AWS Emulator sigue en `eu-west-1` (la fija su
test) porque no depende de la cuenta.

**Terraform con `aws login`.** El perfil `genaipocs` no guarda claves: tiene un `login_session` que
renueva la CLI. El provider `hashicorp/aws` 6.75 lo acepta tal cual (`plan` y `apply` del bootstrap
con `profile = "genaipocs"`), sin `credential_process` ni `export-credentials`.

**Backend remoto.** Equivale a mover el estado de la 14 A (local, workspace `creditos`) a un sitio
compartido entre portátil, CI y worktrees:

| | Azure (14 A) | AWS (13.1) | GCP (15) |
|---|---|---|---|
| Dónde | Carpeta local, workspace `creditos` | Bucket S3 con versionado | Bucket de Cloud Storage |
| Bloqueo | Fichero local | `use_lockfile = true` (fichero `.tflock` en el bucket, sin DynamoDB desde Terraform 1.10) | Nativo del backend `gcs` |
| Quién crea el contenedor | — | `aws-bootstrap`, con estado local y `prevent_destroy` | (la 15) |

El nombre del bucket lleva un sufijo que genera S3 (`bucket_prefix`) y no se versiona: va en
`backend.s3.tfbackend`, como el `terraform.tfvars`. La CI y los tests siguen con
`init -backend=false`.

**Presupuestos en bruto.** Con el plan Free el crédito deja el coste neto en 0, así que un
presupuesto normal no avisaría nunca, y agotar el crédito suspende la cuenta. Los presupuestos
excluyen créditos y reembolsos (`include_credit = false`), como el de GCP (`EXCLUDE_ALL_CREDITS`):

| Presupuesto | Qué mide | Tope | Para qué |
|---|---|---|---|
| `genaipocs-dev-monthly` | Todo el gasto | 32 € (35,16 $; 26 € en la 13.1) | Total del mes; el barrido de la 13.3 lo leerá para borrar la capa efímera por encima del umbral |
| `genaipocs-dev-base` | Solo `layer = base` (`user:layer$base`) | 1 € (1,10 $) | El tope de la capa sin coste persistente; **quitado en la 13.3** (no puede ver gasto en esta cuenta) |

Avisan por correo al 50, 90 y 100 % del gasto real y al 100 % de la previsión. AWS Budgets
solo admite USD: el tope se fija en euros y se convierte con `eur_per_usd` (0,91, el tipo del
14 A.4).

**Etiqueta `layer`.** El provider pone `layer = base` en todo por defecto (`default_tags`); lo que
cobre por existir lo sobrescribe con `layer = ephemeral` y `expires_on` (13.3). La etiqueta sirve
al barrido, no a la facturación: para filtrar el gasto por ella habría que activarla como etiqueta
de asignación de costes, y en esta cuenta solo puede la cuenta pagadora de la organización
(resultados de la 13.3).

**Lo que crea el primer `apply` del módulo.** Además de los presupuestos, `main.tf` y `lane_a.tf`
crean siempre (sin flag, desde la fase 3) las colas SQS con su DLQ, el bucket y los índices de
S3 Vectors, la Knowledge Base con su bucket de documentos y las políticas IAM. Todo es pago por uso
y queda en la capa base; se usa en la 13.4.

```bash
# bootstrap (una vez): bucket del estado
export AWS_PROFILE=genaipocs
terraform -chdir=infra/terraform/aws-bootstrap init
terraform -chdir=infra/terraform/aws-bootstrap plan -var profile=genaipocs -out=bootstrap.tfplan
terraform -chdir=infra/terraform/aws-bootstrap apply bootstrap.tfplan

# módulo aws con el backend S3
cd infra/terraform/aws
cp backend.s3.tfbackend.example backend.s3.tfbackend   # bucket = output state_bucket del bootstrap
cp terraform.tfvars.example terraform.tfvars           # perfil y correo de las alertas
terraform init -backend-config=backend.s3.tfbackend
terraform plan -out=base.tfplan && terraform apply base.tfplan
```

**Créditos de AWS.** El presupuesto era una de las [actividades](fase-13-s-checkpoint.md#creditos-aws)
de 20 $. Creado con Terraform, sin pasar por la consola guiada, AWS lo dio por hecho en minutos:
las actividades que quedan se pueden cumplir también desde el código.

### 13.2 · OIDC de GitHub Actions, plan en las PR y apply aprobado

**Sin claves en GitHub.** Lo mismo que una *federated credential* de Entra ID: GitHub firma un
token OIDC por job (`permissions: id-token: write`) y STS lo cambia por credenciales de 1 h de un
rol si el token cumple su política de confianza. La política mira tres cosas: el emisor (el
proveedor OIDC de `token.actions.githubusercontent.com`), la audiencia (`sts.amazonaws.com`) y el
`sub`, que dice qué repositorio y qué contexto pide las credenciales. Sin la condición de `sub`,
cualquier repositorio de GitHub podría asumir el rol.

El repositorio usa el **`sub` inmutable** de GitHub (`use_immutable_subject`): lleva el ID numérico
del dueño y del repositorio junto a sus nombres. Un repositorio homónimo creado tras un renombrado
o un borrado tiene otros IDs y no hereda el acceso, lo mismo que consigue GCP con su condición por
IDs.

| Rol | Quién lo asume (`sub`) | Permisos |
|---|---|---|
| `genaipocs-dev-github-plan` | `repo:SergioVelmay@42042494/GenAI_PoCs@1405357932:pull_request` y `…:ref:refs/heads/main` | `ReadOnlyAccess`, escribir solo el `.tflock` del estado y `Deny` de lo que cobra o consume |
| `genaipocs-dev-github-apply` | `repo:SergioVelmay@42042494/GenAI_PoCs@1405357932:environment:aws-apply` | `AdministratorAccess` con cuatro `Deny` explícitos |

Los dos van en el **bootstrap**, no en el módulo `aws`: la identidad de la CI no puede depender
del estado que esa misma CI planifica (el mismo motivo que separa `azure-identity` de `azure`).

**Solo lectura no es lo mismo que sin coste.** La política gestionada `ReadOnlyAccess` (versión
193) incluye acciones que cobran o tienen efectos: consultar la Knowledge Base
(`bedrock:Retrieve`) y S3 Vectors (`s3vectors:QueryVectors`), comprobar guardrails, invocar modelos
con clave de API (`CallWithBearerToken`) y recibir mensajes de SQS, que los oculta a sus
consumidores durante el *visibility timeout*. El plan no necesita ninguna, así que el rol lleva una
política `sin-coste-ni-efectos` que las deniega.

**Los límites del apply.** Un `Deny` explícito gana a cualquier `Allow`, también al de
`AdministratorAccess`:

| Denegación | Qué evita |
|---|---|
| `NoTocarLaIdentidadDeLaCI` | Que la CI amplíe su propia confianza o borre los roles (todo salvo `Get*`/`List*` sobre el proveedor OIDC y los dos roles) |
| `NoTocarElBucketDelEstado` | Borrar el bucket o cambiar su política, versionado, ciclo de vida o cifrado |
| `NoBorrarVersionesDelEstado` | Borrar la copia de seguridad del estado (las versiones caducan solas a los 30 días) |
| `NoCredencialesNiCuenta` | Crear usuarios, claves de acceso o contraseñas, y cambios de cuenta, organización o plan Free |

**El workflow `terraform-aws.yml`.** Va aparte de `ci.yml`, que sigue sin secretos ni nube:

- **En cada PR** que toca `infra/terraform/aws`: `init` con el backend S3, `plan` con el rol de
  plan y un resumen en la ejecución. Las PR de forks no reciben token OIDC ni secretos, y las de
  Dependabot usan otros secretos, así que no se ejecuta en ninguna de las dos.
- **Para aplicar**: *Run workflow* en `main` con `apply = true`. El job de plan publica el resumen
  y el job de apply espera la aprobación de Sergio en el environment `aws-apply` (solo rama `main`).
  Al aprobarlo, el job vuelve a planificar con el rol de apply y solo aplica si la **huella** del
  plan (SHA-256 de la lista de acción y recurso) es la del plan aprobado. Si el plan borra o
  reemplaza algo, se para salvo que se haya lanzado con `allow_destroy`. Es la regla de "un apply
  cada vez, revisado" llevada a la CI.
- **Repositorio público.** Cualquiera lee los logs, así que el plan no se imprime: solo la acción y
  el recurso (`ci/plan_summary.py`). El ID de la cuenta va enmascarado (`mask-aws-account-id`), los
  ARN de los roles, el bucket y el correo son secretos, y `budget_email` pasa a `sensitive`. El
  plan aprobado tampoco viaja como artefacto, que se podría descargar y lleva valores: se repite.

| Secreto | Dónde | De dónde sale |
|---|---|---|
| `AWS_PLAN_ROLE_ARN` | Repositorio | `terraform output github_plan_role_arn` del bootstrap |
| `AWS_TFSTATE_BUCKET` | Repositorio | `terraform output state_bucket` del bootstrap |
| `AWS_BUDGET_EMAIL` | Repositorio | `budget_email` de `terraform.tfvars` |
| `AWS_APPLY_ROLE_ARN` | Solo el environment `aws-apply` | `terraform output github_apply_role_arn` del bootstrap |

**Presupuesto `monthly` a 32 €.** La sesión coordinadora recalculó la capa efímera con el crédito
que dejó la actividad de Budgets: 31 €/mes (crédito restante ÷ meses hasta el 04-04-2027, a
0,91 €/$, menos un 15 %). Con el euro de la capa base, el total pasa de 26 € a 32 € (35,16 $).

```bash
export AWS_PROFILE=genaipocs
terraform -chdir=infra/terraform/aws-bootstrap plan -var profile=genaipocs -out=oidc.tfplan
terraform -chdir=infra/terraform/aws-bootstrap apply oidc.tfplan
# secretos desde los outputs, sin mostrarlos
terraform -chdir=infra/terraform/aws-bootstrap output -raw github_plan_role_arn | gh secret set AWS_PLAN_ROLE_ARN
terraform -chdir=infra/terraform/aws-bootstrap output -raw github_apply_role_arn | gh secret set AWS_APPLY_ROLE_ARN --env aws-apply
```

### 13.3 · Barrido de AWS

**La misma red de seguridad que en Azure (14 A.9), con piezas de AWS.** La regla es común
(`cloud_sweeper.policy`, PR #46): se borra lo que lleva `layer = ephemeral` y ha caducado
(`expires_on`), o todo lo efímero si el gasto del mes pasa del 90 % del presupuesto `monthly`. Lo
que cambia por nube es el adaptador (`SWEEPER__CLOUD=aws` → `cloud_sweeper/aws.py`):

| Puerto | Azure (14 A.9) | AWS (13.3) |
|---|---|---|
| Inventario | Resource Graph | Resource Groups Tagging API (`tag:GetResources` con `project` y `environment`) |
| Borrado | `DELETE` de ARM por ID | La API de cada servicio, por tipo de ARN (tabla `_DELETERS`) |
| Gasto | Cost Management del grupo | `budgets:DescribeBudget` del presupuesto `monthly` |
| Dónde corre | Function App Flex Consumption | Lambda Python 3.12 arm64, desplegada como zip |
| Cada hora | Timer de la Function | EventBridge Scheduler `rate(1 hour)` |
| Al pasar el presupuesto | Grupo de acciones con la clave de la función | Tema SNS en los avisos reales del presupuesto (sin claves) |
| Interruptor de borrado | Flag `sweeper-apply` de App Configuration | Variable `sweeper_apply` de Terraform (`SWEEPER__APPLY`) |

**Qué sabe borrar.** Aurora (clúster sin instantánea final e instancia), MSK, ECS (servicio y
clúster), EKS (*node group* y clúster), ALB, NAT Gateway, Elastic IP y AgentCore Runtime. Un tipo
que no está en la tabla sale en el informe como rechazado: el barrido no adivina cómo borrarlo. Un
test comprueba que las acciones IAM de `sweeper.tf` son exactamente las que el código sabe usar.

**El rol solo borra lo efímero.** Las acciones de borrado llevan la condición
`aws:ResourceTag/layer = ephemeral`: aunque el código se equivocara, la capa base no se puede
borrar desde la Lambda. Aurora y MSK, lo efímero que ya existía en el módulo, llevan ahora
`layer = ephemeral` y `expires_on` (`local.ephemeral_tags`).

**El zip.** `build_lambda.py` instala solo `httpx` y `boto3` (las versiones de `uv.lock`) para
arm64 con `uv pip install --target`, añade `cloud_sweeper` y genera un zip determinista
(`services/cloud_sweeper/build/lambda.zip`, ignorado por Git). Va desde el código de la rama: la
imagen de GHCR no hace falta para una Lambda de zip, y `ci.yml` no cambia.

```bash
uv run python services/cloud_sweeper/build_lambda.py        # zip para la Lambda
terraform -chdir=infra/terraform/aws plan -out=sweeper.tfplan  # sweeper_enabled = true en tfvars
terraform -chdir=infra/terraform/aws apply sweeper.tfplan
aws lambda invoke --function-name genaipocs-dev-sweeper --payload '{}' out.json   # simulacro
```

### 13.4 · Modelos de Bedrock en el plan Free

**El plan era Claude 5.5; la cuenta no lo permite.** Se decidió Haiku 5.5 como `strong` y Sonnet
5.5 como juez (commit `f363eea`), pero la primera llamada dio 403: *"anthropic.claude-haiku-5-5 is
not available for this account"*. La cuenta está en el **plan Free** (`aws freetier
get-account-plan-state` → `FREE`), que excluye *"certain AWS Marketplace offers that can incur
charges"* (página de planes de AWS); los modelos de Anthropic se venden por Marketplace. Sergio
eligió seguir en Free con modelos que vende AWS (opción A) y dejar Claude para una posible 13 B con
la cuenta en plan Paid (idea aparcada en `plan-fases.md`).

| Comprobado (26-12-2026, `eu-north-1`) | Resultado |
|---|---|
| `get-foundation-model-availability` de Haiku 4.5, Haiku 5.5 y Sonnet 5.5 | ❌ `agreementAvailability: NOT_AVAILABLE` (autorizado y con región) |
| Lo mismo con Nova Lite | ✅ `AVAILABLE` |
| Formulario de primer uso de Anthropic | No aplica: solo para modelos anteriores a Claude Opus 4.7 (guía de *model access* de Bedrock) |
| Modelos de texto `AVAILABLE` en la cuenta | Nova (Micro, Lite, Pro, 2 Lite), gpt-oss 20B/120B, Qwen3, DeepSeek V3.2, Mistral, Kimi, GLM, Grok, MiniMax y Nemotron |

**Modelos elegidos:**

| Papel | Antes | Ahora | Invocación |
|---|---|---|---|
| `cheap` | Nova Lite | Nova Lite (sin cambio) | perfil `eu.` |
| `strong` (`BEDROCK__CHAT_MODEL_ID`) | Haiku 4.5 | `eu.amazon.nova-2-lite-v1:0` | perfil `eu.` |
| Juez (`BEDROCK__JUDGE_MODEL_ID`) | Sonnet 4.5 | `openai.gpt-oss-120b-1:0` | bajo demanda en la región |
| Harness de AgentCore (Terraform) | Haiku 4.5 | Nova 2 Lite | perfil `eu.` |

El juez es de otra familia que los dos modelos del router: así no puntúa sus propias respuestas.

**Prueba real** (medido el 26-12-2026; `.tmp/smoke_bedrock_13_4.py --budget-eur 0.5`, credenciales
de `aws configure export-credentials`; boto3 no lee el `login_session` de `aws login` sin
`botocore[crt]`):

| Modelo | Prueba | ¿Funciona? | Tokens (ent./sal.) | ms | Coste € |
|---|---|---|---|---|---|
| Nova Lite | texto | ✅ | 13 / 26 | 940 | 0,000006 |
| Nova 2 Lite | texto | ✅ | 60 / 31 | 748 | 0,000104 |
| Nova 2 Lite | salida estructurada (tool forzado) | ✅ | 967 / 91 | 1.047 | 0,000567 |
| Nova 2 Lite | llamada a tool (`auto`) | ✅ `buscar_evento({"ciudad": "Sevilla"})` | 921 / 28 | 640 | 0,000380 |
| gpt-oss-120b | texto | ✅ | 80 / 82 | 648 | 0,000056 |
| gpt-oss-120b | salida estructurada (tool forzado) | ✅ | 169 / 189 | 867 | 0,000126 |
| gpt-oss-120b | salida estructurada (nativa, `outputConfig`) | ❌ respuesta sin texto (JSON vacío) | — | — | — |
| Qwen3 235B | texto | ✅ | 23 / 41 | 674 | 0,000037 |
| Qwen3 235B | salida estructurada (tool forzado) | ✅ | 222 / 52 | 778 | 0,000086 |
| Qwen3 235B | salida estructurada (nativa) | ✅ | 52 / 99 | 1.231 | 0,000090 |
| Titan v2 | embedding | ✅ 1.024 dimensiones | 6 / 0 | — | ~0 |
| **Total** | | | | | **0,0015** |

gpt-oss-120b gana como juez frente a Qwen3 235B: es más barato (0,15/0,60 $ frente a 0,22/0,88 $
por millón) y funciona con el modo por defecto del adaptador (tool forzado). Con `outputConfig`
devuelve el razonamiento sin bloque de texto: si algún día se usa en modo nativo, hay que leerlo
de otra forma.

**Precios** (Price List API de AWS, 26-12-2026, `eu-north-1`; `PriceTable` en dólares):

| Modelo | Entrada $/M | Salida $/M | Caché leída $/M | Caché escrita $/M |
|---|---|---|---|---|
| Haiku 4.5 (antes, `strong`) | 1,00 | 5,00 | 0,10 | 1,25 |
| Nova 2 Lite (`eu.`) | 0,363 | 2,992 | 0,091 | 0 |
| Sonnet 4.5 (antes, juez) | 3,00 | 15,00 | 0,30 | 3,75 |
| gpt-oss-120b | 0,15 | 0,60 | — | — |

**Claude 5 queda soportado en el código** (para la 13 B o cualquier cuenta en plan Paid;
`adapters/bedrock.py`, detección por familia y versión del ID, con tests). Nova y Claude 4.5 no
cambian:

| Comportamiento | Claude 4.5 y Nova | Claude 5 |
|---|---|---|
| `temperature` | Se envía (0 por defecto) | No se envía: un valor no predeterminado da 400 |
| Razonamiento | No hay | Haiku 5.5 lo trae activado; se apaga (`thinking: disabled`). Sonnet 5.5 no admite apagarlo |
| Salida estructurada | Tool use forzado | Haiku 5.5, igual; Sonnet y Opus 5.5+ (y Fable 5.1+) rechazan el tool use forzado: `outputConfig` |
| `choice` de tools distinto de `auto` | Se envía | Sonnet y Opus 5.5+: error local antes de llamar, en lugar del 400 |

Con `LLM_GATEWAY__ENGINE=litellm`, el despliegue de Bedrock de un Claude 5 lleva
`additional_drop_params: ["temperature"]`, que descarta la temperatura solo ahí. Precios de Claude
5.5 (perfil `eu.`, misma fuente y fecha): Haiku 0,11/0,55 $ y Sonnet 2,20/11,00 $ por millón.

## 2. Resultados

### 13.1 (medido el 19-12-2026)

**Verificación previa en `eu-north-1`:**

| Comprobado | Resultado | Consecuencia |
|---|---|---|
| S3 Vectors, Knowledge Bases y AgentCore | ✅ Las tres APIs responden | La región sirve para los carriles A, B y C |
| Modelos | ✅ Nova (Micro, Lite, Pro, Nova 2 Lite), Titan Embed v2, Claude Haiku 4.5 y 5.5, Sonnet 5.5 y Opus 5.5 (`eu.` y `global.`) | Hay modelo `strong` y juez; la elección de Haiku 5.5 va en la 13.4 |
| Rerank de Bedrock | ❌ Ningún modelo de rerank | Sin rerank gestionado en AWS: rerank por LLM o sin rerank (la cuenta no admite otra región) |
| Bedrock Data Automation | ❌ Sin endpoint (`Could not connect to the endpoint URL`) | `DOCUMENTS__PARSER=aws` no funciona en esta cuenta: `document_parsing_enabled` se queda en `false` |
| Router gestionado de Bedrock | ❌ No está (ya se sabía desde la 2.P) | Routing por código |
| Terraform con `aws login` | ✅ Provider 6.75 con `login_session` | Sin claves ni `credential_process` |

**Despliegue:**

| Paso | Resultado | |
|---|---|---|
| `apply` del bootstrap | 7 recursos creados, 0 cambios, 0 borrados | ✅ |
| `init` del módulo con el backend S3 | `Successfully configured the backend "s3"` | ✅ |
| `apply` de la capa base | 15 recursos creados, 0 cambios, 0 borrados | ✅ |
| Estado remoto | `aws/terraform.tfstate` en el bucket (72,8 KB) | ✅ |
| Presupuestos (`describe-budgets`) | `base` 1,10 $ con `TagKeyValue = user:layer$base` y `monthly` 28,57 $, los dos con `IncludeCredit = false`; gasto 0 | ✅ |
| Actividad "Set up a cost budget using AWS Budgets" | `NOT_STARTED` → `COMPLETED` | ✅ |
| Crédito del plan Free (`get-account-plan-state`) | **+20 $** (≈ 18,20 € a 0,91 €/$), el importe de la actividad | ✅ |

**Calidad:** `terraform test` 37/37 en `aws` (2 nuevos) y 1/1 en `aws-bootstrap`; `ruff`, `mypy` y
`pytest` (2280) en verde.

**Coste de la 13.1:** 0 € de momento (Budgets es gratis; el estado y los recursos de pago por uso, sin
tráfico, quedan en céntimos). Se mide en Cost Explorer a las 24 h.

### 13.2 (medido el 20-12-2026)

| Paso | Resultado | |
|---|---|---|
| `apply` del bootstrap | 8 recursos creados (proveedor OIDC, 2 roles, 2 políticas gestionadas y 3 en línea), 0 cambios, 0 borrados | ✅ |
| Confianza del rol de plan (`get-role`) | `aud = sts.amazonaws.com` y `sub` exacto de las PR del repo y de `main` | ✅ |
| Simulador de IAM (`simulate-principal-policy`) | `explicitDeny` por la organización en todo, también para el rol de la propia sesión, que sí funciona: `AllowedByOrganizations = false` | ⚠️ |
| `apply` del presupuesto | 0 creados, 2 cambiados en su sitio (`monthly` 28,57 $ → 35,16 $; `base` solo marca sus avisos como sensibles), 0 borrados | ✅ |
| Environment `aws-apply` | Revisor obligatorio (Sergio) y solo la rama `main` | ✅ |
| Secretos | 3 en el repositorio y 1 en el environment, creados desde los outputs sin mostrarlos | ✅ |
| Primer plan en la PR #40 | `Not authorized to perform sts:AssumeRoleWithWebIdentity` | ❌ |
| `apply` del arreglo (`sub` inmutable) | 0 creados, 2 cambiados en su sitio (confianza de los dos roles), 0 borrados | ✅ |
| Plan en la PR #40, relanzado ([run 50603345208](https://github.com/SergioVelmay/GenAI_PoCs/actions/runs/50603345208)) | Rol de plan asumido; `No changes. Your infrastructure matches the configuration.` en 10 s | ✅ |
| Log público del plan | 0 IDs de cuenta, 0 nombres del bucket; correo, ARN y token como `***` | ✅ |

**Qué pasó con el primer plan.** El repositorio ya emitía el `sub` **inmutable** de GitHub
(`use_immutable_subject`, visible con `gh api repos/<dueño>/<repo>/actions/oidc/customization/sub`):
`repo:SergioVelmay@42042494/GenAI_PoCs@1405357932:pull_request`. Los roles esperaban el formato
clásico, `repo:SergioVelmay/GenAI_PoCs:pull_request`, y STS rechazó el token. El arreglo
(`d477f78`) construye el `sub` con los IDs; antes de escribir una condición de `sub`, hay que mirar
qué formato emite el repositorio.

**Qué pasó con el simulador.** La cuenta de la nueva experiencia está dentro de una organización
que gestiona AWS, y el simulador no evalúa bien sus políticas de control: deniega `s3:GetObject`
incluso al rol con el que funcionan los `apply`. No sirve para probar los roles en esta cuenta; la
prueba es la ejecución real del workflow.

**Calidad:** `terraform test` 2/2 en `aws-bootstrap` y 37/37 en `aws`; `actionlint`, `ruff` y el
test del resumen del plan (5/5) en verde.

**Coste de la 13.2:** 0 € (IAM y los environments de GitHub no cobran).

### 13.3 (medido el 20-12-2026)

| Paso | Resultado | |
|---|---|---|
| Zip de la Lambda | 17,3 MB; dos construcciones seguidas, la misma huella SHA-256 | ✅ |
| Operaciones y parámetros contra los modelos de botocore | Todas existen (11 borrados, inventario y presupuesto) | ✅ |
| `apply` del barrido | 11 creados (Lambda, log group, 2 roles, 2 políticas, horario, tema SNS con política, suscripción y permiso), 1 cambiado en su sitio (`monthly` añade el tema SNS), 0 borrados | ✅ |
| Horario | `rate(1 hour)`, `ENABLED` | ✅ |
| Suscripción del tema del presupuesto | Protocolo `lambda` | ✅ |
| Invocación manual en simulacro | `apply = false`, gasto 0 %, 11 recursos con motivo `base`, 0 a borrar, 0 rechazados | ✅ |
| Duración de la invocación | 6,1 s, 88 MB de 256 MB | ✅ |
| Etiquetas de asignación de costes (`list-cost-allocation-tags`) | `Linked account doesn't have access to cost allocation tags` | ❌ |
| Primer plan de la CI con el barrido | 0 a crear, 1 a cambiar, **11 a borrar** (sin `sweeper_enabled` ni zip en la CI) | ❌ |
| Huella del zip, local → CI (mismas versiones) | `009b049a…` → `e0d91309…`: distinta (zlib-ng frente a zlib) | ❌ |
| Huella del contenido, local → CI | `k8v8AUMR…` → `k8v8AUMR…`: la misma | ✅ |
| `apply` del arreglo | 0 creados, 1 cambiado (código de la Lambda), 1 borrado (presupuesto `base`) | ✅ |
| Plan local y de la CI tras el arreglo ([run 50663761915](https://github.com/SergioVelmay/GenAI_PoCs/actions/runs/50663761915)) | `No changes. Your infrastructure matches the configuration.` | ✅ |
| Plan tras traer la fase 15 (PR #41) | 1 a cambiar: `gcp.py` y `gcp_http.py` entraban en el zip | ❌ |
| `apply` del zip solo con el adaptador de AWS (26-12-2026) | 0 creados, 1 cambiado (código de la Lambda), 0 borrados | ✅ |
| Invocación sin los módulos de Azure y GCP | Gasto 0,02 % del presupuesto, 11 recursos `base`, 0 a borrar | ✅ |
| Plan después | `No changes` | ✅ |

**Qué pasó con las etiquetas de costes.** La cuenta de la nueva experiencia es miembro de una
organización que gestiona AWS, y las etiquetas de asignación de costes solo las activa la cuenta
pagadora. El filtro `user:layer$base` del presupuesto `base` no vería gasto nunca, así que Sergio
decidió quitarlo (con `cost_allocation_tags_enabled`) y medir la capa base en Cost Explorer por
servicio, un día sin nada efímero encendido. El presupuesto `monthly`, que es el que lee el barrido,
no filtra por etiqueta y funciona.

**Qué pasó con el primer plan de la CI.** El plan de la PR salió con 11 recursos a borrar: el
barrido estaba encendido solo en el `terraform.tfvars` local, y la CI no tenía ni esa variable ni el
zip. Si alguien hubiera aplicado desde la CI, el job de apply se habría parado (no admite borrados
sin `allow_destroy`), pero la causa era que lo desplegado no estaba versionado. Arreglo: el workflow
fija `TF_VAR_sweeper_enabled` y construye el zip antes de cada plan, y el zip pasa a ser idéntico en
Windows y en Linux: fuera `bin/` (lanzadores `.exe` con la ruta del Python local) y los `RECORD`;
todas las dependencias con la versión de `uv.lock`, no solo `httpx` y `boto3` (el zip desplegado
llevaba `anyio` 4.16.0 frente a la 4.15.1 del candado), y las entradas ordenadas por su ruta en
texto (ordenar objetos `Path` no distingue mayúsculas en Windows y sí en Linux). Aun así, los bytes
comprimidos dependen de la zlib de quien construye (zlib-ng en el Python del portátil, zlib en la
CI): `source_code_hash` es la huella del **contenido** (nombre y SHA-256 de cada fichero,
`build/lambda.content.sha256`), no la del zip.
El mismo `terraform.tfvars` local lo carga también `terraform test`: los tests se pasan sin él, como
en la CI.

**Calidad:** `pytest` de `cloud_sweeper` 95 (20 nuevos, con clientes falsos), `terraform test`
42/42 en `aws` (6 nuevos; el de la etiqueta de costes, quitado), `ruff` y `mypy` en verde.

**Coste de la 13.3:** ~0 €. Cada hora, 6 s con 256 MB: ~1.100 GB-s al mes, frente a los 400.000
gratuitos de Lambda; Scheduler y SNS, dentro de su capa gratuita.

**Actividad de crédito "Create a web app using AWS Lambda".** La guía de la consola pide una
*function URL*, y por eso se planeó una Lambda aparte (13.3b). No hizo falta: el 26-12-2026,
`aws freetier list-account-activities` la daba como `COMPLETED` con la Lambda del barrido, que no
tiene endpoint público. AWS cuenta la función creada, no la URL; la 13.3b se descarta sin crear
nada.

### 13.4 · RAG en AWS: carriles A y B (medido el 26-12-2026)

Primera vez que los carriles de RAG de AWS corren contra la nube: hasta ahora solo había stubs y el
emulador. Corpus completo, clasificado y con ACL: 116 documentos (114 `public` y 2 `internal`), el
mismo de Azure y GCP. Se lee en solo lectura de `data/synthetic/` de la carpeta principal, porque
el worktree no lo tiene.

| Carril | Ingesta | Resultado |
|---|---|---|
| B. SDK nativo | Producer → SQS → worker → Titan v2 → S3 Vectors | ✅ 116 documentos, 131 chunks y 131 vectores; todo a la primera entrega, DLQ vacía |
| A. Gestionado | `managed_ingestion.py aws --apply` → S3 + sincronización de la KB | ✅ Job `COMPLETE`: 116 escaneados, 116 indexados, 0 fallidos |

**Carril B: retrieval con el golden v2** (`retrieval_eval --engine aws`, 144 preguntas, top-5, solo
vector: S3 Vectors no tiene búsqueda de texto). La ACL va en el filtro de `QueryVectors`:

| Motor | Hit@1 | Hit@5 | Recall@5 | MRR | nDCG@5 | Fugas ACL | p50 |
|---|---:|---:|---:|---:|---:|---:|---:|
| ✅ AWS S3 Vectors + Titan | 0,991 | 1,000 | 0,991 | 0,996 | 0,980 | 0 | 668 ms |
| Azure AI Search, vector (14 A) | 1,000 | 1,000 | 0,952 | 1,000 | 0,979 | 0 | 186 ms |
| Local, `native` vector (hashing) | 0,947 | 1,000 | 0,759 | 0,974 | 0,897 | 0 | 0,2 ms |

Calidad a la par con Azure, con 0 fugas en las 14 preguntas `acl_adversarial`. La latencia incluye
la red desde Madrid a Estocolmo y el embedding de cada consulta en Bedrock.

**Carril A: fidelidad de la KB** (`managed_eval --engine bedrock_kb --budget-eur 0.30`: 10
preguntas con respuesta y 5 sin ella; genera Nova 2 Lite y juzga gpt-oss-120b). La primera
ejecución se quedó en 0 de 10 por dos fallos de nuestro código, no del servicio. Se arreglaron y
se repitió:

| Medida | Antes | Ahora |
|---|---|---|
| Respuestas aceptadas (de 10) | ❌ 0: 5 «texto sin cita» y 5 «span no corresponde» | ✅ 10 |
| Faithfulness de esas 10 | — | ✅ 1,00 en las 10 |
| Juez | ❌ `AccessDeniedException` en la primera llamada | ✅ 0 errores |
| Fugas ACL | 0 | ✅ 0 |
| Sin respuesta (5) | — | ⚠️ 2 rechazadas, 3 respondidas (2 con faithfulness 0,75 y 0,40) |
| p50 | 1.329 ms | 1.531 ms |

Qué pasó, literal:

| Fallo | Caso medido | Arreglo |
|---|---|---|
| La KB deja fuera de la cita el punto final de cada frase, y el validador exigía citar todo lo que no fuera espacio | «Las puertas abren 30 minutos antes del inicio en Lisbon.»: cita de 55 caracteres en una respuesta de 56; el hueco es el `.` | Fuera de las citas solo se admite espacio y una lista cerrada de puntuación de frase (`. , ; : ! ? ¡ ¿ … " ' « » ( )`). No entran `-` ni `%`, que cambian una cifra citada («50» → «-50», «50 %»), ni ninguna letra o cifra |
| El span empieza en el espacio que precede al texto citado, que llega sin él | Span 95–274 (180 caracteres) para un texto de 177: los 3 primeros son ` \n\n` | El texto se busca desde `span.start`, y entre los dos solo puede haber espacio |
| gpt-oss-120b no admite prompt caching y el juez marca `cache_checkpoint` | `AccessDeniedException: ... your request did not allow prompt caching` | `cachePoint` solo para Claude y Nova (`_PROMPT_CACHE`, también con prefijos `eu.` y `global.`); con otros modelos no se envía |

Las dos preguntas rechazadas traían una cita sin referencias («Cita Bedrock sin referencias»). Se
rechazan a propósito: es el comportamiento fail-closed, y cuentan como abstención. Las respuestas
a 2 preguntas `acl_*` usaron solo documentos `public`, sin fugas, pero el juez las puntúa como poco
fieles. Es el mismo patrón de sobre-respuesta que ya se vio en el carril A de las otras nubes.

**Prompt caching por modelo** (`llm_cache_benchmark.py --runs 2`, manual de unos 9.000 tokens). Lo
pidió la coordinadora para comprobar que gpt-oss devuelve 0 aciertos sin error:

| Modelo | Tokens cacheados | Coste sin → con caché | Ahorro |
|---|---:|---|---:|
| ✅ Nova 2 Lite | 9.000 (segunda llamada) | 0,0061 € → 0,0009 € | 85 % |
| ✅ gpt-oss-120b | 0, sin errores | 0,0026 € → 0,0026 € | 1 % |

**Coste del bloque:**

| Concepto | Coste € |
|---|---:|
| Juez gpt-oss-120b | 0,005 (medido) |
| Benchmark de caché | 0,012 (medido) |
| Embeddings de Titan, generación de la KB con Nova 2 Lite, SQS y S3 Vectors | ≈ 0,02 (estimado) |
| **Total** | **≈ 0,04** (tope: 0,50) |

Cost Explorer lo confirmará en un día o dos.

**Cómo se ejecutó** (para repetirlo):
- Las salidas de Terraform y las credenciales temporales de `aws login` van solo en el entorno del
  proceso, a través de un perfil `genaipocs` en ficheros de `.tmp/` que se borran al terminar.
- El `.env` de Sergio no cambia. Se ejecuta desde una copia en `.tmp/` sin `SQS__ENDPOINT_URL`, por
  dos motivos: con un endpoint, el adaptador de SQS usa credenciales ficticias (ElasticMQ), y un
  valor vacío no pisa al `.env` (`env_ignore_empty`).

### 13.4 · Estado de LangGraph en DynamoDB (medido el 26-12-2026)

El orquestador ya puede guardar sus checkpoints en DynamoDB (`dynamodb_checkpointer`, con
`langgraph-checkpoint-aws` 1.3.2), igual que en PostgreSQL. Es el equivalente gestionado de
`AsyncPostgresSaver`: Cosmos DB serverless en Azure y Firestore en GCP. La dependencia va solo en
la imagen de AWS (extra `aws` del orquestador).

**Tabla** (`checkpoints.tf`, capa base, se queda): un apply revisado, 1 recurso creado y nada más.

| Decisión | Valor | Por qué |
|---|---|---|
| Facturación | Bajo demanda | ✅ Sin tráfico, 0 €; 25 GB de almacenamiento en la capa gratuita permanente |
| Caducidad | TTL en `ttl`, 7 días (`DYNAMODB__TTL_SECONDS`) | ✅ La tabla no crece; DynamoDB borra lo caducado sin cobrar escrituras |
| Tope | 25 unidades por segundo de lectura y de escritura | ✅ Un bucle descontrolado se queda en throttling, no en factura |
| PITR | No | Cobra por GB y mes; el estado del orquestador se puede perder sin daño |

**Prueba real:** un caso de reembolso que espera la revisión humana y que otra instancia retoma.
Es el mismo flujo que el test de integración con PostgreSQL, con el LLM simulado:

| Paso | Resultado | Tiempo |
|---|---|---:|
| Triaje → Reembolsos → `request_refund` bloqueada por el harness (`approval_required`) | ✅ Caso pausado | 4.621 ms |
| Saver y grafo nuevos (el "reinicio") leen el caso | ✅ Sigue pausado | — |
| Revisión humana aprobada → reanuda | ✅ `resolved` | 3.634 ms |
| Ítems del caso en la tabla | ✅ 48, todos con `ttl`: caducan en 7,0 días | — |

La latencia incluye la red de Madrid a Estocolmo: en cada paso del grafo, el saver escribe los
metadatos, los trozos del checkpoint y los writes pendientes. El coste es prácticamente 0 €: unas
decenas de escrituras bajo demanda.

**Actividad de crédito "Create your first Amazon DynamoDB table":** justo después de crear la tabla
seguía en `NOT_STARTED`. Con la de Lambda, AWS también tardó en actualizar el estado. ✅ Revisada al
cerrar la 13.5, el mismo día: `COMPLETED`.

### 13.5 · Trazas y métricas en CloudWatch y X-Ray (medido el 26-12-2026)

Tráfico de `scripts/telemetry_demo.py` (modelos simulados, 0 € en tokens) contra el collector de
AWS en local, con credenciales temporales de la cuenta. Un segundo collector delante guarda en un
fichero todo lo enviado, y se compara span a span con el grupo `aws/spans`.

**¿Llega todo?** Cada ronda son 81 trazas (la D, 82):

| Cómo termina el collector | Spans recibidos | Trazas completas |
|---|---:|---:|
| A · Espera de 10 s y `docker stop` | ✅ 238/238 | 81/81 |
| B · `docker stop` (SIGTERM) justo al acabar | ✅ 238/238 | 81/81 |
| C · `docker kill` (SIGKILL) justo al acabar | ❌ 0/238 | 0/81 |
| D · Como B, con la corrección de los contadores | ✅ 239/239 | 82/82 |

Con SIGTERM el collector vacía su lote; con SIGKILL pierde lo que tenga en memoria. En Fargate
(13.7) hay que dejarle tiempo para terminar (`stopTimeout`) y pararlo después de la aplicación.

**Qué se corrige.** Dos fallos que los tests sin nube no podían ver:

| Fallo | Antes | Ahora |
|---|---|---|
| Los contadores llegaban acumulados y `awsemf` descarta el primer valor de cada serie | ❌ Sin coste, tokens, respuestas ni admisiones en CloudWatch | ✅ Las 21 métricas suman lo enviado (coste: 0,005 € = 0,005 €) |
| La alarma de coste sumaba el total por servicio y el desglose por agente | ❌ 0,0100 € con un gasto de 0,0050 € (el doble) | ✅ 0,0050 € con `FROM SCHEMA(..., "service.name")` |

Lo primero se arregla con `cumulativetodelta` en `collector-aws.yaml` (Azure ya lo necesitó en la
14 A.8). Con poco tráfico, la alarma de coste no habría saltado nunca.

**La alarma de coste salta** (`genaipocs-dev-llm-cost-runaway`). Se aplica la consulta corregida con
un presupuesto diario ficticio de 0,03 € (1 recurso cambiado) y se lanza una ronda de la demo:

| Paso | Hora (UTC) | Resultado |
|---|---|---|
| Empieza la ronda | 21:55:17 | Umbral: 0,00094 € en 15 min (el triple del ritmo diario) |
| Termina la ronda y se para el collector | 21:55:32 | ✅ Coste simulado en CloudWatch: 0,0045 € |
| La alarma pasa de `OK` a `ALARM` | 21:56:13 | ✅ 56 s desde el inicio (Azure, 14 A.8: 4 min 25 s) |
| La alarma publica en SNS | 21:56:13 | ✅ Publicado en `genaipocs-dev-alerts` |
| Correo | — | ⚠️ No llega: la suscripción está sin confirmar (`PendingConfirmation`) |

SNS no guarda los avisos para una suscripción sin confirmar: se pierden, y la alarma sigue diciendo
que la acción se ha ejecutado bien. Al desplegar hay que confirmar el correo antes de fiarse de ella.

**Contenido y dimensiones:**

| Comprobación | Resultado |
|---|---|
| Atributos `gen_ai.*` (modelo, tokens, coste, agente, tool) | ✅ Llegan |
| Span trampa con un texto secreto en 7 atributos y en un evento | ✅ El texto no llega a AWS |
| Dimensiones de las métricas EMF | ✅ Solo las declaradas: 37 métricas |
| Retardo desde que acaba el span hasta que se ingiere | 3,0 s de mediana, 4,8 s de máximo |
| Imagen ADOT 0.52.0 | ❌ No trae el procesador `transform`, que borra el contenido de los eventos: se usa `contrib` |

**Transaction Search:**

| Punto | Qué pasa |
|---|---|
| Activarlo | 6 min 4 s; el destino pasa a `CloudWatchLogs` |
| Indexado (regla `Default`) | Pasa solo del 0 % al 1 %: 1 traza indexada de 244. ⚠️ Los grupos de X-Ray (`errors`) y los resúmenes solo ven las indexadas; las demás se consultan en `aws/spans` |
| `aws/spans` | Lo crea AWS con 30 días. Terraform no puede crearlo (prefijo `aws/` reservado): 1 día de retención por CLI y borrado a mano al cerrar |
| `/aws/application-signals/data` | ⚠️ También lo crea AWS, sin caducidad: Application Signals se activa solo y publica 112 métricas propias. Mismo tratamiento |

**Volumen y coste** (0,54 $/GB en `eu-north-1`, API de precios; 0,91 €/$):

| Concepto | Medido |
|---|---:|
| Tamaño medio de un span | 1,15 KB (Application Insights: ~1,3 KB) |
| Un caso asíncrono de 14 spans | 16,3 KB (Application Insights: ~18 KB) |
| Proyección de spans con 1.000 casos al día | ~0,47 GB/mes, ~0,23 €/mes |
| Logs de Application Signals | La mitad más: 0,45 MB por 0,88 MB de spans |
| 37 métricas propias activas todo el mes (0,30 $ cada una) | ⚠️ ~10 €/mes sin capa gratuita |
| Ingesta de toda la sesión (1,4 MB) | < 0,01 € |

A escala de PoC lo caro son las métricas, no las trazas: cada agente nuevo añade 4. Queda por ver en
Cost Explorer cómo se facturan Application Signals y sus 112 métricas.

**Cierre de la sesión** (`observability_enabled = false`, un apply revisado de 20 s):

| Qué | Resultado |
|---|---|
| Recursos de Terraform | ✅ 10 borrados, 0 creados, 0 cambiados; no queda ninguna alarma |
| `aws/spans` y `/aws/application-signals/data` | ✅ Borrados por CLI, tras comprobar que solo tenían datos de la demo y de la sonda |
| Destino de las trazas de X-Ray | ⚠️ Seguía en `CloudWatchLogs`: Terraform lo quita del estado, pero no cambia la cuenta. ✅ Devuelto a `XRay` por CLI en unos 6 min |
| Regla de indexado `Default` | ✅ Vuelve sola al 0 % al devolver el destino |
| Rol `AWSServiceRoleForCloudWatchApplicationSignals` | ⚠️ Lo creó AWS y sigue en la cuenta; no cuesta nada |

Un `destroy` limpio no garantiza que la cuenta vuelva a su estado anterior: los ajustes de cuenta hay
que comprobarlos aparte. El destino se devuelve con
`aws xray update-trace-segment-destination --destination XRay`.

<a id="13-6-aurora"></a>

### 13.6 · Aurora PostgreSQL con pgvector (medido el 27-12-2026)

El RAG del carril B sobre Aurora Serverless v2, el equivalente de PostgreSQL Flexible Server de la
[14 A.5](fase-14-a-azure-creditos.md#14-a5-medido-el-08-12-2026), con el mismo corpus y las mismas
144 preguntas. Efímera: creada, medida y destruida el mismo día.

**El plan Free no admite el clúster normal** (`FreeTierRestrictionError`): exige la *configuración
exprés*. El provider de Terraform (6.75) no la expone y CloudFormation sí, así que
`vector_db_express.tf` la crea como una pila de un solo recurso, con su plan y su `destroy`.

| Aspecto | Clúster en VPC (`vector_db.tf`) | Exprés (`vector_db_express = true`) |
|---|---|---|
| Plan Free de AWS | ❌ Rechazado | ✅ |
| Red | VPC y grupo de seguridad para una IP | ⚠️ Pasarela pública, sin filtro por IP |
| Acceso | Contraseña maestra en Secrets Manager e IAM | ✅ Solo IAM, también `postgres` |
| Versión | 17.12 | 17.9 (la que pone AWS), pgvector 0.8.1 |
| Topes | Los de la variable | 4 ACU y 1 GiB (aquí, 0–2 ACU) |

**Creación, acceso y carga:**

| Prueba | Resultado | Medido |
|---|---|---:|
| `terraform apply` (1 recurso) | ✅ | 37 s |
| Contraseña falsa, y conexión sin TLS | ✅ Rechazadas las dos | — |
| `verify-full` con las CA públicas | ✅ | — |
| Migraciones con el usuario de la aplicación | ❌ `permission denied to create role` (0004) | — |
| Migraciones con `postgres` por IAM | ✅ 10 pasos | 16,4 s (Azure: 7 s) |
| Ingesta por SQS con embeddings de Titan | ✅ 116 documentos, 131 chunks, 0 errores | 74 s (Azure: 6,1 s) |
| Volver a publicar los 116 | ✅ 116 `unchanged` | 28 s |

La migración 0004 crea el rol `genaipocs_analyst`: migra el usuario maestro y la aplicación
(`genaipocs_app`, con `rds_iam`) recibe solo `USAGE`, DML y ese rol. Es también el reparto correcto
de privilegios. Gran parte de la diferencia de tiempo es red: ~100 ms por ida y vuelta (`SELECT 1`).

**Búsqueda** ([informe](../evals/reports/aws/retrieval-databases-hnsw.md)):

| Estrategia | nDCG@5 Aurora | nDCG@5 Azure | p50 Aurora | p50 Azure | Fugas ACL |
|---|---:|---:|---:|---:|---:|
| BM25 | 0,875 | 0,875 | 658 ms | 36 ms | ✅ 0 |
| Vectorial | 0,980 | 0,979 | 1.913 ms | 170 ms | ✅ 0 |
| Híbrida | 0,941 | 0,937 | 1.935 ms | 176 ms | ✅ 0 |
| Híbrida + rerank | 0,878 | 0,889 | 1.954 ms | 178 ms | ✅ 0 |
| `parent-child` | ⚠️ Sin evaluar entera | 0,937 | 15.227 ms (12 preguntas) | 770 ms | — |

- **La calidad es la misma que en Azure**, y la vectorial iguala a S3 Vectors (0,980, p50 667 ms).
- **La latencia mide la red, no Aurora:** desde un portátil en Madrid, con tres evaluaciones a la
  vez. En la base, la búsqueda vectorial tarda 0,7–1,3 ms (`EXPLAIN ANALYZE`). Se repite desde
  dentro de AWS en la 13.7.
- **`parent-child` pide los documentos padre uno a uno** (N+1): 15,2 s por pregunta frente a 1,8 s
  de la vectorial en las mismas 12. Con 20 preguntas, los mismos aciertos que la híbrida. El arreglo
  (traerlos en una consulta) es código común y va en otra PR.
- **HNSW no se usa:** con 131 filas el planificador prefiere el recorrido completo, como en Azure.

**Pausa a 0 ACU y conexiones:**

| Prueba | Resultado | Medido |
|---|---|---:|
| Pausa sin conexiones (`auto_pause` de 300 s) | ✅ | ~5 min |
| Primera conexión con la base en pausa | ⚠️ | 17,6 s (despierta: 1,0 s) |
| Una sola conexión ociosa | ⚠️ Impide la pausa: 7 min abierta y sin pausar | — |
| Conexión abierta más de 15 min (lo que dura el token) | ✅ Ociosa y activa siguen vivas | 18 min |
| Primera ronda de esa prueba | ⚠️ Se cortaron una conexión ociosa y la evaluación; causa desconocida, sin eventos en RDS | — |

Para Genaipocs: la pausa a 0 sirve para entornos de prueba, no para la parte pública. 17,6 s de
espera no son aceptables, y basta un pool con una conexión abierta para que nunca se pause.

**Coste y cierre:**

| Concepto | Medido |
|---|---:|
| Consumo hasta el borrado | 1,12 ACU·h, **0,14 €** (0,14 $/ACU·h, 0,91 €/$; tope 1 €) |
| Encendida todo el mes al mínimo de 0,5 ACU | ~47 €/mes, sin disco ni E/S |
| Actividad de crédito "Aurora o RDS" | ✅ `COMPLETED` |

| Borrado (4 recursos, un apply revisado) | Resultado |
|---|---|
| Pila, clúster e instancia | ✅ Borrados en unos 11 min; plan posterior, `No changes` |
| Instantáneas, copias automáticas, secretos y logs de RDS | ✅ 0 |
| Recursos con `layer = ephemeral` | ✅ 0; la capa base, los checkpoints y el barrido, intactos |
| Espera de Terraform | ⚠️ Falló a los 10 min con `ExpiredToken`; AWS terminó el borrado por su cuenta |

**Credenciales de `aws login`:** son temporales y caducan en minutos. Un proceso largo no puede usar
una copia exportada: la primera evaluación falló así. Con un perfil `credential_process` que llama a
`aws configure export-credentials`, boto3 las renueva solo. Terraform tuvo el mismo fallo al esperar
el borrado; se resuelve comprobando la cuenta y repitiendo el `plan`.

### 13.7 · Edge y retrieval en ECS Fargate (medido el 01-01-2027)

Primera parte de la 13.7: la puerta pública (`edge_api`) y `retrieval` sobre S3 Vectors, con las
imágenes ARM64 de GHCR por digest (`aws-sha-228008e`), un balanceador abierto solo a la IP de quien
prueba y usuarios de prueba en Cognito. Terraform: `services.tf`, apagado por defecto
(`services_enabled = false`).

**Antes de desplegar (sin coste):**

| Comprobación | Resultado |
|---|---|
| Firma de las imágenes de edge y retrieval con cosign | ✅ Válida en las dos |
| Arranque en local de la imagen de edge de `dc9c381` con S3 Vectors y Titan | ❌ `ModuleNotFoundError: No module named 'openai'` |
| Lo mismo con `228008e` (arreglo de la PR #82) | ✅ `/health` 200; 236 MiB edge y 186 MiB retrieval |
| 5 servicios × 3 nubes con solo el SDK de cada nube (`check_cloud_variant.py`, ya en la CI) | ✅ 15 de 15 |

El fallo estaba en la imagen, no en Terraform: desplegada, la tarea se habría parado al arrancar.

**Despliegue y borrado:**

| Paso | Resultado | Tiempo |
|---|---|---:|
| Crear | ✅ 22 nuevos, 1 cambio (el barrido pasa a borrar), 0 borrados | 4 min 19 s |
| De ello, el balanceador | — | 2 min 24 s |
| Borrar | ✅ 22 borrados, con usuarios y logs | 3 min 54 s |
| Restos (clústeres, balanceadores, IP elásticas, interfaces de red, Cognito, logs) | ✅ 0 | — |

**Calidad: el mismo golden contra el servicio desplegado** (144 consultas, estrategia `vector`):

| Métrica | En local (13.4) | Desplegado |
|---|---:|---:|
| hit@1 | 0,991 | 0,991 |
| hit@5 | 1,000 | 1,000 |
| nDCG@5 | 0,980 | 0,980 |
| Fugas de permisos | 0 | ✅ 0 |

**Acceso:**

| Caso | Resultado |
|---|---|
| Anónimo, plan `public` y plan `internal` | ✅ 200, con límites de 5, 20 y 120 |
| Token roto | ✅ 401 |
| *Access token* de Cognito (no lleva `aud`) | ✅ 401: solo vale el *ID token* |
| `X-Forwarded-For` falsificada, dos IP distintas | ✅ El contador sigue bajando (4 → 3 → 2) |
| Dos clientes reales con IP distintas | ⚠️ Sin probar |

La prueba de la IP falsificada demuestra que inventarse la cabecera no da cuota extra. **No
demuestra que edge vea la IP del cliente**: si viera la del balanceador, el contador bajaría igual y
todos los anónimos compartirían cuota. Se comprueba en la segunda parte, con `client.address` en las
trazas.

**Latencia desde un portátil en España** (incluye la red hasta Estocolmo):

| Llamada | p50 | p95 | n |
|---|---:|---:|---:|
| edge `/health` | 115 ms | 217 ms | 20 |
| edge `/ask` (extractivo, sin LLM) | 333 ms | 445 ms | 15 |
| retrieval, búsqueda vectorial | 292 ms | 386 ms | 15 |

**Qué pasa si se para la única tarea de edge** (`aws ecs stop-task`):

| Momento | Qué pasó |
|---:|---|
| 0 s | Se pide la parada; la tarea sigue respondiendo |
| ~28 s | ECS la retira del balanceador y lanza la sustituta |
| 29 s | ❌ Empiezan los 503 |
| ~57 s | La sustituta entra en el balanceador (10,5 s de descarga de la imagen) |
| 59 s | ✅ Vuelve a responder: **30 s sin servicio**, 38 peticiones fallidas |

La tarea parada terminó con código 0. Con dos tareas, la otra debería seguir atendiendo (sin
probar). Para la parte pública de Genaipocs, el mínimo son dos tareas en dos zonas.

**Consumo y coste:**

| Concepto | edge | retrieval |
|---|---:|---:|
| CPU máxima (de 0,5 vCPU) | 44 % | 28 % |
| Memoria máxima (de 2 GB) | ⚠️ 7 % | ⚠️ 5 % |

| Coste (precios de la API, 01-01-2027; 0,91 €/$) | Importe |
|---|---:|
| Encendido: 2 tareas, balanceador y 4 IP públicas | ~0,09 €/h |
| Sesión de unos 12 minutos (estimado, sin leer aún en la factura) | ~0,03 € |
| Golden de 144 consultas (embeddings, cota superior) | 0,00005 € |

Sobra memoria: en la segunda parte, 1 GB por tarea.

**Barrido en modo real:** `SWEEPER__APPLY` ya es `true`. Con los servicios ya borrados, la Lambda
clasificó 15 recursos como base y 6 como vigentes, y no borró nada. Los 6 eran el clúster, los
servicios y las tareas recién destruidos: el índice de etiquetas de AWS los sigue devolviendo un
tiempo. Por eso «vigente» en el inventario no demuestra que algo siga encendido; se confirma con la
API del servicio.

### 13.7 · Identidad entre servicios con STS (medido el 01-01-2027)

El gateway MCP y el orquestador no guardan claves: STS firma un JWT de 5 minutos por destino
(`GetWebIdentityToken`, PR #87). Es el papel del flujo OBO de Entra, con una diferencia: **el emisor
es de toda la cuenta**. Cualquier rol con el permiso obtiene un token válido, así que cada servidor
comprueba además quién lo pidió.

| Caso, con tokens reales | Resultado |
|---|---|
| Lo pidió el rol del gateway | ✅ Aceptado |
| Mismo `aud` y mismas etiquetas, otro rol | ✅ Rechazado |
| `aud` de otro servidor, o firma alterada | ✅ Rechazado |
| A2A: rol permitido / otro rol | ✅ 200 / 403 |
| A2A: token de otro especialista / sin token | ✅ 401 / 401 |
| IAM: `aud` no permitido, etiqueta de más o más de 300 s | ✅ `AccessDenied` |

| Dato | Valor medido |
|---|---|
| `sub` con un rol asumido | ARN del rol, no de la sesión |
| `aud` | Una cadena |
| Tamaño y vida del token | 1.190 bytes, 300 s |

- **Dos permisos de IAM y no uno:** `sts:TagGetWebIdentityToken` solo admite condiciones sobre las
  etiquetas; el `aud`, la duración y el algoritmo se limitan en `sts:GetWebIdentityToken`.
- ⚠️ **CloudTrail guarda el cliente de cada petición:** el evento (de gestión) lleva el `aud`, el
  `customer_id` y el scope, pero no el token. El historial dura 90 días y no se puede borrar, así que
  `customer_id` tiene que ser un identificador opaco, nunca un correo.
- La federación saliente queda activa en la cuenta (`outbound_identity_enabled`, capa base). Se puede
  desactivar; al reactivarla, AWS cambia las claves de firma. Coste: ni la documentación consultada
  lo menciona ni la API de precios lo lista.

### 13.7 · MCP, gateway, agentes y Aurora en ECS (medido el 01-01-2027)

El recorrido completo de Genaipocs en AWS, con una identidad distinta en cada salto y sin claves:

```mermaid
flowchart LR
  U["Cliente<br/>(ID token de Cognito)"] -->|balanceador, solo la IP de quien prueba| G["Gateway MCP"]
  G -->|"JWT de STS por servidor (5 min)"| M["3 servidores MCP"]
  M -->|DNS interno| T["ticketing_api"]
  T -->|token de IAM| A[("Aurora exprés")]
  O["Orquestador<br/>(rol de IAM)"] -->|JWT de STS por especialista| S["3 agentes A2A"]
  S --> T
  S --> B["Bedrock y S3 Vectors"]
```

**Gateway desplegado**, las mismas pruebas que en la 14 B:

| Prueba | Resultado |
|---|---|
| `tools/list` con el token del usuario | ✅ 6 tools, de los tres servidores |
| Sin token, token roto o firma alterada | ✅ 401 |
| ID token de edge (otro `aud`) o *access token* | ✅ 401 |
| Pedido de otro cliente (`get_order` y `request_refund`) | ✅ `not_found` |
| `list_my_orders` con `limit = 20` | ✅ Denegado por la política (máximo 10) |
| Usuario de Cognito sin cliente asignado | ✅ Error, ningún dato |
| `ticketing_api` y servidor MCP por su IP pública | ✅ No responden |

| Reembolso (lo decide el dominio) | Respuesta |
|---|---|
| Reembolsable y en plazo | ✅ `approved`, 50,00 USD |
| El mismo pedido otra vez | ✅ `rejected`: ya reembolsado |
| Evento que no los admite | ✅ `rejected`, 0,00 EUR |

**Latencia de `list_my_orders`** (p50; tramos, de las trazas):

| Tramo | AWS | Azure (14 B) |
|---|---:|---:|
| Visto por el cliente, desde el portátil | 168 ms | 672 ms |
| Dentro del gateway | 41 ms | 512 ms |
| `ticketing_api` con su base de datos | 12 ms | 206 ms |

⚠️ No compara nubes: en la 14 B, PostgreSQL estaba en otra región y el gateway pedía un token a Entra
en cada llamada. Aquí todo está en `eu-north-1`. Son 20 llamadas en AWS y 12 en Azure.

**Agentes con Nova 2 Lite**, llamados con el rol del orquestador:

| Caso | Resultado | Duración |
|---|---|---:|
| Plazo de reembolso (Conocimiento) | ✅ Responde con cita del corpus | 2,5 s |
| Reembolso de un pedido propio | ✅ Queda pendiente de aprobación humana | 2,5 s |
| Reembolso del pedido de otro cliente | ✅ «No he encontrado ningún pedido» | 2,0 s |
| Queja por la cola (Creativo) | ✅ Borrador pendiente de aprobación | 1,6 s |
| «¿Capital de Australia?» (Conocimiento) | ✅ No contesta y reconduce | 1,0 s |
| Sin token / otro rol / token de otro especialista | ✅ 401 / 403 / 401 | — |

**⚠️ Qué pasó: «Todos los proveedores han fallado».** La cuenta admite 20 peticiones por minuto a
Nova 2 Lite y la cuota no se puede ampliar. Una eval lanzada a la vez que los agentes la agotó:
fallaron los 5 casos de los agentes y 28 de los 40 de la eval. Espaciando las llamadas, 0 errores. Con
este límite, AWS sirve aquí para validar, no para medir carga con LLM.

**Evaluaciones con modelos de AWS:**

| Evaluación | AWS | GCP (15.4) |
|---|---:|---:|
| No contesta a lo ajeno a Genaipocs | 20/20 | 20/20 |
| Atiende dudas legítimas | 18/20 | 17/20 |
| Coste de las 40 respuestas | 0,05 € | 0,29 € |

Los 2 fallos de AWS son el mismo caso repetido: «¿puede ir mi hija de 10 años al Silent Disco de
París?». El agente busca el evento, no lo encuentra y no consulta la guía, que dice que es para mayores
de 18. Su respuesta literal:

> Lo siento, pero no puedo responder a preguntas sobre eventos que no están en nuestro catálogo. Si
> tienes el ID del evento o más detalles, estaré encantado de ayudarte a consultar su política de
> acompañantes.

No se cambia el prompt por un solo caso.

| Guías solo en inglés, pregunta en español (Hit@3, Titan) | Filtro (antes) | Preferencia (ahora) |
|---|---:|---:|
| Vectorial | 0/19 | 19/19 |
| Híbrida | 0/19 | 17/19 |
| BM25 | 0/19 | 9/19 |

Las políticas y FAQ no empeoran (30/30). Coste: 0,0009 €.
[Ámbito](../evals/reports/aws/knowledge-scope-llm.md) ·
[Idioma](../evals/reports/aws/language-preference.md).

**Edge con dos tareas:**

| Qué | Una tarea | Dos tareas, en dos zonas |
|---|---:|---:|
| Peticiones fallidas al parar una | 38 (30 s) | **0 de 111** |
| Hasta volver a tener todas las tareas | 59 s | 40 s |

- ✅ `client.address` es la IP del cliente en las 22 peticiones de edge: ni la del balanceador ni la
  falsificada en `X-Forwarded-For`.
- ⚠️ **La cuota por cliente se multiplica por el número de tareas.** El contador está en la memoria de
  cada una: tres peticiones anónimas seguidas dejaron 4, 4 y 3 disponibles. Con más de una tarea hace
  falta Redis, que el código ya admite (`RATE_LIMIT__BACKEND=redis`).

**Consumo y coste:**

| Concepto | Medido |
|---|---:|
| Memoria máxima, de 1 GB | 23 % |
| CPU máxima | 100 % en un agente, 89 % en edge |
| Aurora | 2 ACU como máximo, 0,77 ACU-hora |
| Crear 100 recursos | 6 min 40 s |
| Borrarlos | 18 min; Aurora, 11 min 28 s |
| Coste estimado de la sesión (tope, 2 €) | ~0,6 € |

El coste es la estimación por horas y consumo, sin leer aún en la factura. Todo lo efímero está
borrado: 100 recursos, ninguno de la capa base. X-Ray volvió a su destino y se borraron
los dos grupos de logs, que solo tenían trazas de esta sesión.

### 13.7 · Casos por colas SQS (02-01-2027)

Un cliente abre un caso en la web y recibe un 202 al instante. El triaje y el especialista, que tardan
segundos, trabajan detrás de una cola, y los workers bajan a cero cuando no hay casos.

```mermaid
flowchart LR
  U["Cliente"] -->|"POST /cases"| E["edge"]
  E -->|"caso + evento, una transacción"| A[("Aurora")]
  A -->|outbox| R["worker-relay<br/>siempre 1 tarea"]
  R --> Q1[["support-emails"]] --> T["worker-triage<br/>0 a 2 tareas"]
  R --> Q2[["case-triaged-*<br/>3 colas"]] --> C["worker-cases<br/>0 a 2 tareas"]
  T -->|evento| A
  C -->|evento| A
  C -->|"A2A con JWT de STS"| S["3 especialistas<br/>(internos)"]
```

**Decisiones:**

| Decisión | Por qué |
|---|---|
| El relay va aparte y siempre encendido | edge también escribe en el outbox: con los workers a cero, nadie publicaría el primer caso ni los despertaría |
| Escalado por pasos, no *target tracking* (**cambia lo previsto en la 10.6**) | Con un techo de 2 tareas, los mensajes por tarea no aportan; *target tracking* baja despacio y puede quitar una tarea ocupada |
| Sube si hay casos que nadie ha cogido | Un caso ya en curso no pide otra tarea |
| Un email despierta también a `worker-cases` | Así está listo cuando acaba el triaje, sin esperar a otra alarma |
| Baja a cero tras 3 minutos sin casos en espera **ni en curso** | Nunca se corta un caso a medias por escalado |
| Techo de 2 tareas y 10 peticiones por minuto en cada una | La cuota de Bedrock es fija: 20 por minuto en toda la cuenta |
| Solo el relay publica en las colas | Un worker comprometido no puede inventar casos para otro |
| Los especialistas dejan el balanceador | Ya no los llama quien prueba, sino `worker-cases`, cuyo rol no puede asumir nadie más |

**Comparativa:**

| | Azure (14 B) | AWS (13.7) | GCP (15) |
|---|---|---|---|
| Quién escala | KEDA, integrado en Container Apps | Application Auto Scaling con alarmas de CloudWatch | CREMA |
| Señal | Cola de Service Bus | Visibles y en curso de SQS, cada minuto | Backlog de Pub/Sub |
| A cero | ✅ | ✅ | ✅ |
| Relay | Dentro de los workers | Tarea propia | Por decidir |

**Probado en local y sin coste** (contenedor de solo lectura, PostgreSQL y AWS Emulator):

| Prueba | Resultado |
|---|---|
| Caso dado de alta con el código de edge | ✅ El relay lo publica en `support-emails` al primer intento |
| Relay y triaje con las variables de Terraform | ✅ Arrancan y se conectan |
| `worker-cases` | ⚠️ Arranca hasta pedir el token a STS, que solo existe en AWS |
| Parada con SIGTERM, con 30 s de plazo | ✅ Relay, 0,8 s; triaje, 6,2 s (espera al *long polling* de SQS) |
| Cada usuario de Aurora hace lo suyo y nada más | ✅ 14 tests contra PostgreSQL |

**Qué pasó:** los permisos de edge eran `INSERT ON outbox_events`, y el alta de un caso fallaba con
`permission denied for table outbox_events`. SQLAlchemy añade `RETURNING outbox_events.id`, y eso es
leer: hace falta `SELECT (id)`. El test de integración lo encontró antes de desplegar.

**Qué puede fallar en el escalado, comprobado antes de desplegar:**

| Riesgo | Qué pasa |
|---|---|
| Una cola sin uso durante 6 h deja de publicar métricas | ✅ Una alarma por cola para subir: una dormida no tapa a las demás. ⚠️ Al despertar, su primer dato puede tardar hasta 15 min |
| No hay datos | ✅ Ni sube ni baja: mejor una tarea de más que un caso cortado |
| «En curso» no se publica a cero | ✅ Sí se publica con la cola activa: 182 ceros de 183 datos el 26-12-2026 |
| Bajar con un caso en marcha | ✅ La alarma suma en espera y en curso, y pide 3 minutos seguidos a cero porque son valores aproximados |
| Un caso llega justo al bajar | ⚠️ Vuelve a la cola a los 5 min y gasta una de sus 5 entregas antes de la DLQ |

**Coste de tenerlo encendido** (API de precios de AWS, 02-01-2027, 0,91 €/$):

| Concepto | Coste € al día |
|---|---:|
| Relay: 0,25 vCPU y 1 GB (ARM) | 0,28 € |
| IPv4 pública del relay | 0,11 € |
| Aurora, que no se pausa porque el relay la sondea (0,5 ACU) | ~1,5 € |
| Alarmas: 14 métricas, 10 gratis | 0,01 € |
| Triaje y casos a cero | 0 € |

El coste fijo no está en los workers, sino en mantener la base de datos despierta. En producción, con
tráfico continuo, Aurora no se pausaría de todas formas.

Fuentes: [métricas de SQS](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-available-cloudwatch-metrics.html),
[colas inactivas](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/monitoring-using-cloudwatch.html),
[escalado por pasos](https://docs.aws.amazon.com/autoscaling/application/userguide/step-scaling-policy-overview.html) y
[escalado de ECS con SQS](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/service-autoscaling-queue.html).

#### Primera medida en AWS (02-01-2027)

Desplegado con las imágenes `aws-sha-e0eaee4` (firmas verificadas): 138 recursos en 7 min 45 s. Un caso de
la web con los workers a cero, seguido en **una sola traza** de edge al especialista:

| Momento | Desde el alta |
|---|---:|
| edge responde 202 (primera petición, desde el portátil) | 0,7 s |
| El relay publica en `support-emails` | 1 s |
| La alarma pide el triaje | 1 min 52 s |
| Triaje hecho y siguiente cola publicada | 2 min 44 s |
| La alarma pide `worker-cases` | 6 min 45 s |
| **Caso resuelto** | **7 min 39 s** |
| Workers otra vez a cero | 12 min 53 s |

| A dónde va el tiempo | Duración |
|---|---:|
| Trabajo de verdad: triaje (0,75 s) y especialista (4,1 s) | 4,8 s |
| Esperar a las métricas de SQS y arrancar tareas | 7 min 34 s |

**Qué pasó y qué se cambió:**

| Hallazgo | Cambio |
|---|---|
| ⚠️ Dos esperas seguidas: las métricas de SQS llegaron con 2 min de retraso en la primera cola y 4 en la segunda | El aviso de `support-emails` despierta a los dos workers. Sin medir todavía |
| ❌ Un segundo `apply` reemplazaba los 7 registros de DNS interno: el provider no lee de vuelta `health_check_custom_config {}` | `ignore_changes` en `services_agents.tf`. El plan siguiente ya solo cambiaba las 2 alarmas |
| ⚠️ La sesión de AWS caducó a mitad del `apply` y falló un guardado del estado | El siguiente guardado entró y no se perdió nada. Renovar la sesión justo antes de cada `apply` |
| ⚠️ Con la base de datos caída, el relay reintenta dos veces por segundo sin espaciarse | Se recupera solo, pero llena los registros. Pendiente: espera creciente |

El cliente del caso salió del claim firmado (`custom:customer_id`) ✅ y el agente solo consultó sus
pedidos. La pregunta era general, «¿con cuánta antelación puedo pedir el reembolso?», y el triaje la
mandó a Reembolsos, que pidió aclarar el pedido en lugar de explicar el plazo.

**La red de seguridad, probada de verdad.** El portátil se suspendió con todo encendido. A las 14:52 UTC
caducó lo efímero y a las 15:12 el barrido borró solo las tareas, el balanceador y Aurora. Sin él, el
entorno habría seguido cobrando.

| Coste de la sesión (estimado, tope 2 €) | € |
|---|---:|
| 12 tareas, 5,2 h | 0,85 € |
| 14 IPv4 públicas y balanceador | 0,46 € |
| Aurora, 3,09 ACU-hora | 0,39 € |
| **Total** | **~1,7 €** |

Después, Terraform borró los 114 recursos que quedaban, sin coste por horas. No queda nada efímero.

**Falta medir:** el caso con los dos workers despertando a la vez, la subida a 2 tareas con una ráfaga y
los rechazos de `POST /cases` (sin token, sin cliente, caso de otro). Hace falta otro despliegue.

## 3. Comparativa Azure ↔ AWS ↔ GCP

| Pieza | Azure (14 A / 14 B) | AWS (13) | GCP (15) |
|---|---|---|---|
| Credenciales de Terraform en local | `az login` con perfil aislado (`AZURE_CONFIG_DIR`) | `aws login` (`login_session` en el perfil, sin claves) | ADC de usuario con `CLOUDSDK_CONFIG` aislado |
| Estado remoto | Local por workspace (14 A); remoto en la 14 B | S3 + `use_lockfile` | Cloud Storage |
| Presupuesto en bruto | `consumption_budget` del grupo (los créditos no descuentan) | `aws_budgets_budget` con `include_credit = false` | `google_billing_budget` con `EXCLUDE_ALL_CREDITS` |
| Presupuesto de una capa | Grupo de recursos propio | Filtro `TagKeyValue` (etiqueta activada para costes) | Filtro por etiqueta o proyecto |
| Moneda del presupuesto | Euros | Solo USD (se convierte) | La de la cuenta de facturación (EUR) |
| CI sin claves | *Federated credential* de Entra ID | Proveedor OIDC de IAM + `AssumeRoleWithWebIdentity` | Workload Identity Federation (pool + proveedor) |
| Quién obtiene credenciales | (la 14 B) | Rol de plan: PR del repo y `main`; rol de apply: solo el environment `aws-apply` | Solo `main` (condición por IDs numéricos del repo y del dueño) |
| Aprobación del apply | Environment de GitHub | Environment `aws-apply` con revisor y huella del plan | Environment de GitHub (la 15) |
| Barrido programado | Function App (timer) | Lambda en zip + EventBridge Scheduler | (la 15) |
| Barrido al pasar el presupuesto | Grupo de acciones con la clave de la función | Tema SNS en los avisos reales, sin claves | (la 15) |
| Que el barrido no toque la base | Lo filtra el código | Condición `aws:ResourceTag/layer` en el rol, además del código | (la 15) |

## 4. Decisiones y límites

- **`eu-north-1` y no Organizations:** una región basta para aprender y el cambio de tipo de cuenta
  es irreversible. El coste: sin rerank gestionado ni Bedrock Data Automation en AWS, lo que se
  documenta como diferencia de paridad en lugar de forzar otra región.
- **Un presupuesto y no dos (13.3):** el total protege el crédito (la cuenta se suspende si se
  agota) y es el que lee el barrido. El de la capa base iba a comprobar la promesa de "céntimos al
  mes", pero no puede ver gasto en esta cuenta: esa promesa se mide en Cost Explorer.
- **Bootstrap aparte con estado local:** el bucket del estado no puede guardarse en sí mismo;
  `prevent_destroy` evita que un `destroy` del módulo se lleve el estado de todo lo demás.
- **Sufijo del bucket generado por S3:** el nombre de un bucket es global; en lugar del ID de la
  cuenta (que no se escribe en el repo público), un sufijo que no se versiona.
- **Límite:** sin etiquetas de asignación de costes (las activa la cuenta pagadora de la
  organización), el gasto no se puede separar por capa; se separa por servicio.
- **Lo desplegado, versionado en el workflow:** las variables de la capa base desplegada van como
  `TF_VAR_*` en `terraform-aws.yml`; el `terraform.tfvars` local solo añade lo personal (perfil y
  correo) y debe coincidir.
- **Plan en las PR con credenciales (difiere de GCP):** ver el plan antes de fusionar es el valor
  del workflow, así que el rol de plan confía en las PR del propio repositorio; los forks no
  reciben token. GCP solo da credenciales a `main`.
- **`sub` inmutable con IDs:** IAM solo condiciona por los claims estándar (`aud`, `sub`), pero el
  repositorio ya emite el `sub` inmutable, que lleva los IDs numéricos; la condición exacta sobre
  él da la misma garantía que la de GCP sin personalizar nada.
- **`AdministratorAccess` con denegaciones y no permisos a medida:** el módulo crea IAM, S3, SQS,
  KB, AgentCore, Step Functions...; acotar cada acción sería frágil. Lo que protege la CI y el
  estado va en `Deny` explícitos; el siguiente paso sería un *permissions boundary*.
- **El plan no viaja entre jobs:** el apply lo repite y compara huellas; la huella cubre acción y
  recurso, no los valores, que es lo que se puede mostrar en un repositorio público.
- **Barrido en zip y no en contenedor:** una Lambda de zip arranca en 80 ms y no necesita ECR ni
  copiar la imagen de GHCR; el zip sale del código de la rama y es reproducible.
- **El borrado, acotado en IAM y no solo en el código:** la condición por etiqueta en el rol es la
  segunda llave; en Azure solo la tiene el código.
- **Borrar con la API de cada servicio:** AWS no tiene un `DELETE` genérico por ID como ARM; Cloud
  Control API es lo más parecido, pero no cubre todos los tipos y cada uno tiene sus opciones.
- **Aurora exprés por CloudFormation dentro de Terraform (13.6):** la alternativa era un script
  aparte o pasar al plan Paid, que pierde el freno de gasto. Límite: pasarela pública sin filtro por
  IP; solo para sesiones cortas con datos sintéticos.
- **Borrado real por defecto desde la 13.7:** `sweeper_apply = true` (decisión de Sergio, 01-01-2027, en
  las tres nubes). Hasta entonces, simulacro. Lo efímero lleva `expires_on` con hora y zona, y se sigue
  destruyendo a mano al terminar: el barrido es la red de seguridad, no el procedimiento.

## 5. Pendientes

- `parent-child` en PostgreSQL: traer los padres en una sola consulta (código común, PR aparte) y
  evaluarla entera.
- Coste de la capa base en Cost Explorer por servicio, un día sin nada efímero encendido.
- Barrido: ya borra de verdad (13.7), pero aún no ha tenido nada caducado que borrar. Falta ver un
  borrado real.
- Cuota por cliente compartida entre las tareas de edge: Redis (`RATE_LIMIT__BACKEND=redis`).
- 13.7, tercera parte: segunda medida de los casos por colas SQS (dos workers a la vez, ráfaga y rechazos).
- Primera ejecución real de `terraform-aws.yml`: el plan en la PR #40 prueba el rol de plan; el
  apply desde la CI llega cuando el workflow esté en `main` (*Run workflow* solo existe allí).
- Lo que necesite nube y no quepa en el tope de la sesión, en
  [pendientes-cloud.md](pendientes-cloud.md).

## 6. Parte sin coste (PR #40)

La fase se fusiona en dos PR: esta, con lo que no tiene coste persistente y ya está aplicado, y otra
de la misma fase con lo efímero (13.4 en adelante). Lo que queda en `main` coincide con lo aplicado:
el plan de `terraform-aws.yml` sobre `main` no tiene cambios pendientes.

| Queda en `main` | Estado en la cuenta |
|---|---|
| Bootstrap: bucket del estado, proveedor OIDC y roles de plan y apply | Aplicado (13.1 y 13.2) |
| Presupuesto `monthly` en bruto, 32 € (35,16 $) | Aplicado; avisos por correo y por SNS al barrido |
| SQS con DLQ, S3 Vectors, Knowledge Base y políticas IAM (desde la fase 3) | Aplicado, sin tráfico |
| Workflow `terraform-aws.yml`: plan en las PR y apply aprobado | Plan probado en la PR #40; el apply se prueba ya en `main` |
| Barrido: Lambda, Scheduler cada hora, tema SNS y roles | Aplicado; en simulacro hasta la 13.7, borra desde el 01-01-2027 |
| Aurora, MSK, ECS, EKS, AgentCore y el resto de lo que cobra por existir | En el código, apagado (`*_enabled = false`); Aurora y MSK ya con etiquetas efímeras |

**Medido:** los resultados de la 13.1, la 13.2 y la 13.3 (sección 2): bootstrap, presupuesto, OIDC
con el `sub` inmutable, plan en la PR sin valores en el log y barrido en simulacro.

**Coste esperado de la capa base:** céntimos al mes, por debajo del euro del checkpoint S→13.

| Pieza | Por qué cuesta (o no) | Esperado al mes |
|---|---|---|
| Bucket del estado (S3, versionado) | Unos KB y pocas peticiones por plan | < 0,01 € |
| SQS, S3 Vectors y Knowledge Base | Pago por uso, sin tráfico | 0 € |
| Lambda del barrido | ~1.100 GB-s al mes frente a 400.000 gratuitos | 0 € |
| Scheduler, SNS y CloudWatch Logs (14 días) | Dentro de la capa gratuita | 0 € |
| Budgets, IAM y OIDC | No cobran | 0 € |

Sin presupuesto por capa (13.3), la comprobación es medir en Cost Explorer, por servicio, un día
sin nada efímero encendido.

**Pendiente para la siguiente PR:** esa medición, el primer apply desde la CI en `main`, un borrado real del barrido y las subfases 13.4 a 13.11.

## Preguntas y respuestas

En [preguntas-y-respuestas.md](preguntas-y-respuestas.md#fase-13) (se añaden al cerrar la fase).
