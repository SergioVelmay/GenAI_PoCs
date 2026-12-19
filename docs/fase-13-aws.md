# Fase 13 · Despliegue en AWS (nube principal de Genaipocs)

**Objetivo:** llevar Genaipocs a AWS con IaC y CI/CD en dos capas
([checkpoint S→13](fase-13-s-checkpoint.md#presupuesto)): una **capa base sin coste persistente**
(1 € por periodo de facturación, en bruto) y una **capa efímera** que se crea, se prueba y se
destruye en la sesión (25 € al mes del crédito del plan Free). Sesión propia en el worktree
`../GenAI_PoCs-13`, rama `fase/13`; la coordinación con la 14 B y la 15, en la sesión coordinadora.

| Subfase | Commit | Qué |
|---|---|---|
| 13.1 | (este commit) | Región `eu-north-1` (cambio del plan), Terraform con `aws login`, backend S3 con bloqueo nativo, presupuestos en bruto de la capa base y del total, y actividad de crédito del presupuesto |

## Arquitectura

```mermaid
flowchart LR
  Dev["Portátil (aws login, perfil genaipocs)"] -->|"terraform apply (estado local)"| BS["aws-bootstrap"]
  BS --> ST["Bucket S3 del estado (versionado, solo TLS)"]
  Dev -->|"terraform plan / apply"| AWS["Módulo aws"]
  AWS -->|"estado + .tflock"| ST
  AWS --> BASE["Capa base: layer = base"]
  BASE --> BUD["Presupuestos en bruto: monthly 26 € y base 1 €"]
  BASE --> PAY["SQS, S3 Vectors y Knowledge Base (pago por uso)"]
  AWS -.->|"flags *_enabled (13.3 en adelante)"| EF["Capa efímera: layer = ephemeral + expires_on"]
```

| Pieza | Dónde vive |
|---|---|
| Bucket del estado remoto (estado propio, local) | `infra/terraform/aws-bootstrap` (test: `tests/bootstrap.tftest.hcl`) |
| Backend S3 con configuración parcial | `infra/terraform/aws/versions.tf` y `backend.s3.tfbackend` (ignorado; plantilla `.example`) |
| Presupuestos y etiqueta de asignación de costes | `infra/terraform/aws/main.tf` (`aws_budgets_budget.this`, `aws_ce_cost_allocation_tag.layer`; test: `tests/budgets.tftest.hcl`) |
| Variables personales (perfil, correo de las alertas) | `infra/terraform/aws/terraform.tfvars` (ignorado; plantilla `terraform.tfvars.example`) |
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
presupuesto normal no avisaría nunca, y agotar el crédito suspende la cuenta. Los dos presupuestos
excluyen créditos y reembolsos (`include_credit = false`), como el de GCP (`EXCLUDE_ALL_CREDITS`):

| Presupuesto | Qué mide | Tope | Para qué |
|---|---|---|---|
| `genaipocs-dev-monthly` | Todo el gasto | 26 € (28,57 $) | Total del mes; el barrido de la 13.3 lo leerá para borrar la capa efímera por encima del umbral |
| `genaipocs-dev-base` | Solo `layer = base` (`user:layer$base`) | 1 € (1,10 $) | El tope de la capa sin coste persistente |

Los dos avisan por correo al 50, 90 y 100 % del gasto real y al 100 % de la previsión. AWS Budgets
solo admite USD: el tope se fija en euros y se convierte con `eur_per_usd` (0,91, el tipo del
14 A.4).

**Etiqueta `layer`.** El provider pone `layer = base` en todo por defecto (`default_tags`); lo que
cobre por existir lo sobrescribirá con `layer = ephemeral` y `expires_on` en la 13.3, antes de que
se aplique nada efímero. Para que el presupuesto base vea gasto, `layer` tiene que estar activada
como etiqueta de asignación de costes, y AWS solo deja activarla cuando ya la ha visto en algún
recurso (hasta 24 h): `cost_allocation_tags_enabled = true` en un segundo `apply`.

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

## 3. Comparativa Azure ↔ AWS ↔ GCP

| Pieza | Azure (14 A / 14 B) | AWS (13) | GCP (15) |
|---|---|---|---|
| Credenciales de Terraform en local | `az login` con perfil aislado (`AZURE_CONFIG_DIR`) | `aws login` (`login_session` en el perfil, sin claves) | ADC de usuario con `CLOUDSDK_CONFIG` aislado |
| Estado remoto | Local por workspace (14 A); remoto en la 14 B | S3 + `use_lockfile` | Cloud Storage |
| Presupuesto en bruto | `consumption_budget` del grupo (los créditos no descuentan) | `aws_budgets_budget` con `include_credit = false` | `google_billing_budget` con `EXCLUDE_ALL_CREDITS` |
| Presupuesto de una capa | Grupo de recursos propio | Filtro `TagKeyValue` (etiqueta activada para costes) | Filtro por etiqueta o proyecto |
| Moneda del presupuesto | Euros | Solo USD (se convierte) | La de la cuenta de facturación (EUR) |

## 4. Decisiones y límites

- **`eu-north-1` y no Organizations:** una región basta para aprender y el cambio de tipo de cuenta
  es irreversible. El coste: sin rerank gestionado ni Bedrock Data Automation en AWS, lo que se
  documenta como diferencia de paridad en lugar de forzar otra región.
- **Dos presupuestos y no uno:** el total protege el crédito (la cuenta se suspende si se agota) y
  el de la capa base comprueba la promesa de "céntimos al mes". El barrido solo actúa con el total.
- **Bootstrap aparte con estado local:** el bucket del estado no puede guardarse en sí mismo;
  `prevent_destroy` evita que un `destroy` del módulo se lleve el estado de todo lo demás.
- **Sufijo del bucket generado por S3:** el nombre de un bucket es global; en lugar del ID de la
  cuenta (que no se escribe en el repo público), un sufijo que no se versiona.
- **Límite:** el presupuesto base no ve gasto hasta activar la etiqueta `layer` (segundo `apply`).

## 5. Pendientes

- Segundo `apply` con `cost_allocation_tags_enabled = true` cuando AWS haya visto la etiqueta
  `layer` (a partir del 20-12-2026).
- Tope mensual de la capa efímera: el crédito ha crecido con la actividad, así que la sesión
  coordinadora recalcula los 25 €/mes con la regla del checkpoint (crédito restante ÷ meses hasta
  el 04-04-2027, menos un 15 %).
- Lo que necesite nube y no quepa en el tope de la sesión, en
  [pendientes-cloud.md](pendientes-cloud.md).

## Preguntas y respuestas

En [preguntas-y-respuestas.md](preguntas-y-respuestas.md#fase-13) (se añaden al cerrar la fase).
