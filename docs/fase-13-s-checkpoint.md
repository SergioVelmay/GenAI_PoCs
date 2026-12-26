# Checkpoint S→13 · Capa sin coste y coordinación de las fases 13, 14 B y 15

**Objetivo:** avanzar a la vez en las tres nubes personales (AWS en la 13, Azure en la 14 B y GCP
en la 15) empezando por todo lo que se puede tener levantado **sin coste** o por céntimos, con un
tope de **1 € por nube y periodo de facturación**, y dejar lo caro como efímero. Este doc es la
fuente de la coordinación: accesos, presupuesto, candidatos por nube, créditos de AWS y reparto de
sesiones. Sin código ni recursos creados. Rama `fase/13-14b-15-coordinacion` (19-12-2026).

| Subfase | Commit | Qué |
|---|---|---|
| S→13.1 | `5fcb492` | Accesos comprobados, **cambio del plan** (capa sin coste persistente y crédito de AWS para lo efímero), candidatos por nube, actividades de crédito de AWS y coordinación de sesiones |
| S→13.2 | `357bf77` | Azure en pago por uso y facturación de GCP reabierta: las tres nubes desbloqueadas |
| S→13.3 | `e09d85f` | Lo que deja la 13.1: región `eu-north-1`, actividades que cuentan con Terraform y tope de AWS recalculado a 31 € al mes |
| S→13.4 | `4794930` | Lo que deja la 15.1: proyecto de GCP, capa base de coste 0, presupuestos con barrido por Pub/Sub, imágenes en GHCR y dos lecciones de Terraform en GCP |
| S→13.5 | `682774f` | Lo que deja la 14 B.1: capa base de Azure, dos presupuestos (fase y capa base por etiqueta), sin servicios gratis de 12 meses, MFA para escribir en ARM y estado local de la 14 A al fusionar |
| Imágenes | PR #43 (fusionada) | Dockerfiles de `edge_api` y `retrieval`, smoke test `services-images` en cada PR y `publish-images` en `main`: cuatro imágenes en GHCR para x86 y ARM, firmadas con cosign sin claves |
| Imágenes por nube | PR propia (`ci/imagenes-por-nube`) | La 14 B.5 vio que las imágenes no llevaban ningún SDK de nube (solo respondían al `/health` en la nube). Extras `azure`, `aws` y `gcp` en los cuatro servicios, `ARG CLOUD` en los Dockerfiles y una variante por nube en GHCR (`azure-sha-<7>`...), además de la base; job `cloud-extras` en cada PR |
| Imagen de `ticketing_api` | PR propia (`ci/imagen-ticketing`) | La 14 B.8b necesita `ticketing_api` en Container Apps, y la 13 y la 15 la necesitarán para sus MCP. Dockerfile con el mismo patrón, extras por nube (el SDK del token de PostgreSQL), smoke del `/health` sin base de datos y `genaipocs-ticketing-api` en GHCR (base y variante por nube, firmadas) |
| Parte sin coste en main | PR #42, #41 y #40 (20-12-2026) | Las tres fases fusionan su capa base, presupuestos y barrido antes de terminar; lo efímero sigue en una PR nueva por fase. La #41 se fusionó sin traer antes la #42: la CI de `main` comprobó la combinación |
| `cloud_sweeper` | PR propia (`feat/cloud-sweeper-multinube`) | Núcleo multinube del barrido: `SWEEPER__CLOUD`, adaptador por módulo (`build_ports`), gasto del presupuesto pasado por el disparador de eventos y caducidad en formato de etiqueta de GCP. La 13 y la 15 añaden `aws.py` y `gcp.py` encima |
| Cierre | último commit de la PR #39 | Las tres nubes con su capa base (13.1, 14 B.1 y 15.1), preguntas y respuestas, README y estado |

## 1. Cómo se reparte el trabajo

```mermaid
flowchart LR
  C["Sesión coordinadora (carpeta del repo)"] -->|"decisiones y docs comunes"| D["AGENTS.md, plan, pendientes"]
  C -->|"mensajes de estado"| A["Sesión 13 · AWS (worktree)"]
  C -->|"mensajes de estado"| Z["Sesión 14 B · Azure (worktree)"]
  C -->|"mensajes de estado"| G["Sesión 15 · GCP (worktree)"]
  A --> NA["Cuenta de AWS"]
  Z --> NZ["Suscripción de Azure"]
  G --> NG["Proyecto de GCP"]
```

| Pieza | Dónde vive | Qué toca |
|---|---|---|
| Sesión coordinadora (`fases-13-14-15-clouds-sin-coste`) | Carpeta principal del repo, rama `fase/13-14b-15-coordinacion` | Este doc, `AGENTS.md`, `docs/plan-fases.md`, `docs/pendientes-cloud.md` y las decisiones que afectan a varias nubes |
| Sesión de la 13 (AWS) | Worktree `../GenAI_PoCs-13`, rama `fase/13` | `infra/terraform/aws`, código de AWS y `docs/fase-13-*.md` |
| Sesión de la 14 B (Azure) | Worktree `../GenAI_PoCs-14b`, rama `fase/14-b` | `infra/terraform/azure`, código de Azure y `docs/fase-14-b-*.md` |
| Sesión de la 15 (GCP) | Worktree `../GenAI_PoCs-15`, rama `fase/15` | `infra/terraform/gcp`, código de GCP y `docs/fase-15-*.md` |

**Modo mixto (decidido el 19-12-2026).** La coordinación es real: desde esta sesión se toman las
decisiones comunes y se pide el estado a las otras por mensaje (Claude Code permite mensajes entre
sesiones locales). Pero cada nube se trabaja en **su propia sesión**, porque los permisos, las
preguntas y la revisión de cada `plan` antes del `apply` salen en el terminal de esa sesión, y la
regla 7 exige el `apply` en primer plano. Descartados:

- **Una sola sesión que cambie de rama:** las tres fases irían en serie, el contexto se llenaría con
  las tres nubes y cambiar de rama con trabajo a medias obliga a `stash` o a commits intermedios.
- **Subagentes desde aquí para el despliegue:** no pueden preguntar a Sergio y ejecutarían el `apply`
  en segundo plano. Sí valen para tareas sueltas sin `apply` (redactar Terraform, revisar precios).

**Worktrees sin Docker.** Un worktree es una carpeta más en disco (`uv` reutiliza su caché); la
memoria la gasta Docker, y las fases de despliegue no lo necesitan (Terraform, CLI y `pytest` sin
`-m integration`). Si hace falta, se levanta en un solo sitio y una sola vez: cada carpeta crearía
su propio proyecto de compose y chocarían los puertos. No hay que abrir las tres sesiones a la vez:
cada una arranca cuando su nube está desbloqueada.

**Estado de Terraform.** El de Azure de la 14 A vive en la carpeta principal (workspace `creditos`)
y no se toca. Cada sesión de nube empieza con un estado nuevo y lo pasa a un **backend remoto** en
su primera subfase (S3, Blob Storage o Cloud Storage: céntimos), porque los worktrees no comparten
el estado local.

## 2. Accesos comprobados (19-12-2026, solo lectura)

| Nube | Sesión de la CLI | Cuenta | Qué falta | |
|---|---|---|---|---|
| AWS | Perfil `genaipocs` (`aws login`, `eu-north-1`) | Plan Free activo con crédito hasta el 04-04-2027 | Nada para empezar | ✅ |
| Azure | Perfil `.azure-genaipocs`, cuenta personal | Suscripción nueva de **pago por uso** (`PayAsYouGo_2014-09-01`, cuenta Microsoft Customer Agreement), `Enabled`, sin límite de gasto y vacía; la antigua deshabilitada ya no aparece | Nada para empezar (el ID, solo en `terraform.tfvars`, ignorado) | ✅ |
| GCP | Perfil `.gcloud-genaipocs`, cuenta personal | Cuenta de facturación de 2018 **reabierta** (EUR) con tarjeta nueva, sin proyectos | Crear el proyecto `genaipocs-dev-<sufijo>` (con confirmación, en la 15) | ✅ |

Al principio, Azure (suscripción `Disabled`) y GCP (facturación cerrada) no admitían crear nada.
Sergio los activó el mismo 19-12-2026: los dos pasos exigen tarjeta y aceptar condiciones de pago
y no tienen comando de CLI. Lo que se aprendió:

- **Azure:** la prueba caducada no se actualizó; queda una suscripción nueva de pago por uso. En
  pago por uso no hay límite de gasto: el presupuesto solo avisa, y por eso cuentan el barrido y la
  acción al 90 %.
- **GCP:** la consola oculta las cuentas cerradas en la lista. Se abre por enlace directo
  (`console.cloud.google.com/billing/<id>`) y el botón de reabrir está en la barra de acciones o en
  la descripción general, no en el aviso de "cuenta cerrada". Añadir la tarjeta no basta.

## 3. Presupuesto (cambio del plan)

<a id="presupuesto"></a>

Decidido el 19-12-2026. Sustituye en parte al [presupuesto de las fases 13–15](plan-fases.md#presupuesto-despliegues):

| Capa | AWS (13) | Azure (14 B) | GCP (15) |
|---|---|---|---|
| **Sin coste, persistente** | 1 € por periodo de facturación | 1 € por periodo de facturación | 1 € por periodo de facturación |
| **Efímera** (se crea, se prueba y se destruye en la sesión) | Crédito del plan Free: **31 € al mes** como tope (25 € hasta el recálculo del 19-12-2026) | 10 € por fase (sin cambios) | 10 € por fase (sin cambios) |
| Periodo de facturación | Mes natural (el actual acaba el 31-12-2026) | Se lee en Cost Management al reactivarla | Mes natural (el actual acaba el 31-12-2026) |

- **Qué cambia:** hasta ahora nada se quedaba levantado entre sesiones. Ahora sí puede quedarse lo
  que cueste céntimos, siempre que todo el periodo quepa en 1 €. Si lo medido a las 24 h proyecta
  más de 1 € hasta el fin del periodo, ese recurso pasa a efímero.
- **Cada nuevo periodo:** se renueva 1 € y se revisa con lo medido en el anterior.
- **AWS mide en bruto:** el tope de 1 € cuenta lo que consume del crédito, aunque no se pague con
  la tarjeta (como ya hacía el presupuesto de GCP).
- **Por qué 31 € al mes en AWS:** el crédito se reparte entre los meses que quedan hasta el
  04-04-2027 (unos 3,5), con margen. Agotarlo antes de tiempo **suspende la cuenta** (el plan Free
  no cobra a la tarjeta: al acabar el crédito o el plazo, hay 90 días para pasar a Paid). Si el
  crédito crece con las [actividades](#creditos-aws), el tope mensual se recalcula aquí con
  `aws freetier get-account-plan-state` (crédito restante ÷ meses que quedan, menos un 15 % de
  margen).
- **Recálculo del 19-12-2026** (tras la actividad del presupuesto, 13.1): con el crédito restante,
  106 días hasta el 04-04-2027 (3,5 meses), 1 $ = 0,91 € (tipo del repo, 08-12-2026) y un 15 % de
  margen, salen **31 € al mes** (antes, 25 €). El presupuesto mensual en bruto de la 13 sube a 32 €
  (31 € efímeros + 1 € de la capa base).

## 4. Criterio de "sin coste" (igual en las tres nubes)

- Entra lo que tiene una **capa gratuita permanente** o cobra **solo por uso** y sin tráfico queda en
  céntimos. Nada que cobre por hora encendido.
- **Fuera desde el principio** (cobran por estar encendidos): IPv4 pública y NAT Gateway de AWS,
  Azure Container Registry, Cloud SQL, AlloyDB, Vector Search de GCP, AI Search de pago, clústeres
  EKS, AKS y GKE, y Fargate siempre encendido.
- **Imágenes en GHCR** (gratis con el repo público), para no pagar registros.
- **Red de seguridad desde la primera subfase:** presupuesto de 1 € con alertas al 50, 90 y 100 %,
  etiqueta de caducidad en todo recurso efímero y `cloud_sweeper` que borra lo caducado.
- **Cada candidato se comprueba en la página oficial de precios** en su sesión, con la fecha: las
  capas gratuitas cambian a menudo.

## 5. Candidatos por nube

Punto de partida para cada sesión, no una lista cerrada.

| Nube | Persistente sin coste (1 €) | Efímero | Antes de empezar |
|---|---|---|---|
| AWS | IAM y OIDC de la CI, Budgets, Lambda, SQS/SNS, EventBridge, Step Functions, DynamoDB, S3 + S3 Vectors (céntimos), Cognito Lite, Bedrock por token (Nova) | Aurora Serverless v2, ECS Fargate, EKS, AgentCore, MSK Serverless, API Gateway + WAF **Decidido en la 13.1:** `eu-north-1`, sin funciones avanzadas ni Organizations (el repo pasa de `eu-west-1` a `eu-north-1`). En esa región **no hay** rerank de Bedrock ni Bedrock Data Automation: diferencia de paridad |
| Azure | Managed Identity, Entra ID, presupuesto, Container Apps y Functions Flex (escalan a cero), Service Bus Basic, Key Vault, App Configuration Free, Language F0, Cosmos DB con capa gratuita (aprovisionado a 1.000 RU/s: en serverless no existe), Log Analytics con tope diario, Foundry por token | AI Search Basic, PostgreSQL Flexible, AKS, APIM, Front Door, alertas de log (~0,85 €/mes: casi todo el euro, así que solo en las sesiones efímeras) | **Comprobado en la 14 B.1:** `PayAsYouGo` **sin** servicios gratis de 12 meses, así que PostgreSQL B1ms y AI Search son efímeros |
| GCP | Proyecto, WIF de la CI, presupuesto, Cloud Run y Cloud Run functions, Pub/Sub, Firestore, Secret Manager, Scheduler, Artifact Registry (menos de 0,5 GB), Gemini Flash-Lite por token | Cloud SQL o AlloyDB, Agent Retrieval, GKE, Managed Kafka, RAG Engine | Facturación reabierta (la capa Always Free solo funciona con facturación activa) |

**Modelos de Bedrock en `eu-north-1`** (comprobado el 19-12-2026 con `list-inference-profiles`):
Nova (Micro, Lite, Pro y Nova 2 Lite) y Claude Haiku 5.5, Sonnet 5.5 y Opus 5.5 con perfiles `eu.`
y `global.`. Claude se vende como oferta de **Marketplace** (sin reembolsos): hay que comprobar si
el crédito del plan Free lo cubre, con una invocación de céntimos (que **acepta el EULA**: pedir
confirmación) y Cost Explorer al día siguiente. Nova es de Amazon y sí lo cubre. Con esto se decide
el modelo `strong` de AWS (Haiku 4.5 → Haiku 5.5).

## 6. ¿Una nube gratis como almacén para las demás?

Sirve, pero no como dependencia en tiempo de ejecución:

- **El almacén común gratuito ya existe:** el repo (datos sintéticos, prompts versionados con
  candado, evals, código e IaC) y GHCR para las imágenes. Los prompts no necesitan ninguna nube.
- **Lo caro de regenerar son los embeddings, y dependen del modelo** (Titan, `text-embedding-3-small`
  y `gemini-embedding` no son intercambiables): entre nubes se reutilizan los chunks y sus
  metadatos; los vectores, solo en la misma nube.
- **Bases vectoriales gratis para siempre:** Cosmos DB con capa gratuita (Azure) y Firestore con
  búsqueda vectorial (GCP). En AWS, S3 Vectors cobra céntimos.
- **Decisión:** cada nube guarda en su capa sin coste los embeddings de su modelo y los entornos
  efímeros cargan desde ahí en lugar de volver a calcularlos. Migrar datos entre nubes (por
  ejemplo, Cosmos DB → S3 Vectors) puede ser una subfase didáctica aparte. Que un servicio de una
  nube lea de otra mientras funciona queda fuera: secretos cruzados y paridad rota.

<a id="creditos-aws"></a>

## 7. Créditos de AWS por actividades

Comprobado el 19-12-2026 con `aws freetier list-account-activities`: hay 7 actividades de 20 $ cada
una y está completada la del playground de Bedrock. AWS anuncia **200 $ como máximo** por cuenta en
el plan Free (100 $ al darse de alta y 100 $ por actividades), así que quedan **4 actividades útiles
como máximo (80 $)**.

| Actividad | ¿Prevista en la 13? | Dónde | Plan | |
|---|---|---|---|---|
| Presupuesto con AWS Budgets | Sí | `aws_budgets_budget` en `infra/terraform/aws/main.tf` | Primera subfase (capa base, coste 0) | ✅ |
| Primera tabla de DynamoDB | No (el repo solo la cita como alternativa) | — | Checkpointer de LangGraph con DynamoDB (`langgraph-checkpoint-aws`) o tabla de prueba; coste 0 | ⚠️ |
| Web app con Lambda | Sí, con otro uso | Lambda para los *triggers* de indexación (sin Terraform aún) | Completada por la Lambda del barrido de la 13.3, aunque no tiene URL de función (comprobado el 26-12-2026); la Lambda mínima con URL que se decidió el 20-12-2026 ya no hace falta | ✅ |
| Base de datos Aurora o RDS | Sí | `aws_rds_cluster.vector_db` en `infra/terraform/aws/vector_db.tf` | Subfase del carril B de retrieval, efímera | ✅ |
| Lanzar una instancia de EC2 | No | — | Solo si el tope permite más de 4: `t4g.micro` unos minutos y se termina (céntimos) | ❌ |
| Web full-stack con Amplify | No | — | Solo si el tope permite más de 4; céntimos y se borra | ❌ |

- **Cómo se apunta:** cada vez que una sesión vaya a crear uno de estos recursos, lo dice antes del
  `apply` y comprueba después el estado de la actividad (`list-account-activities`). Lo que no
  necesite la fase se crea y se borra solo por el crédito (20 $ por céntimos), siempre con
  confirmación.
- **Cuentan aunque se creen con Terraform** (comprobado en la 13.1, 19-12-2026): el presupuesto de
  `infra/terraform/aws` pasó la actividad a `COMPLETED` en minutos, sin la consola guiada. Quedan 3
  útiles: DynamoDB, Lambda y Aurora o RDS. **La de Lambda la completó la Lambda del barrido**
  (13.3), sin URL de función: quedan DynamoDB y Aurora o RDS (26-12-2026).
- Cuando el crédito suba, se recalcula el tope mensual de la [capa efímera](#presupuesto).

## 8. Siguientes pasos

1. ~~Sergio pasa Azure a pago por uso y reabre la facturación de GCP~~ (hecho el 19-12-2026).
2. Sesión de la 13: `git worktree add ../GenAI_PoCs-13 -b fase/13 origin/main`, abrir Claude Code en
   esa carpeta y arrancar con `iniciar-fase` (fase 13 con este doc como alcance). Primera subfase:
   decisión de región y cuenta, presupuesto (actividad de crédito), backend remoto y red de
   seguridad. **Hecha la 13.1** (PR #40): `eu-north-1` sin Organizations; Terraform (proveedor 6.75)
   acepta la sesión de `aws login` sin más; estado en S3 (bucket creado por
   `infra/terraform/aws-bootstrap`, cuyo propio estado es local en el worktree); presupuestos en
   bruto de 1 € (capa base) y mensual.
3. Igual para la 14 B y la 15 cuando su nube esté desbloqueada. **Hecha la 15.1** (PR #41,
   19-12-2026): proyecto `genaipocs-dev-<sufijo>` vinculado a la facturación (EUR), estado en Cloud
   Storage (backend `gcs`) y capa base aplicada (128 recursos de coste 0). Presupuestos: mensual de
   1 € (50, 90 y 100 %) y de la fase de 11 € (10 € efímeros + 1 €, periodo propio hasta el
   31-03-2027), los dos con aviso por Pub/Sub para el barrido, que al 90 % del de la fase borra toda
   la capa efímera (descartado desvincular la facturación). Imágenes en **GHCR público**, que Cloud
   Run lee sin registro propio.
   **Hecha la 14 B.1** (PR #42, 19-12-2026): capa base aplicada en la suscripción personal, estado
   remoto en una cuenta de Storage (módulo `infra/terraform/azure-state`), `azurerm` 4.81 → 5.16 (en
   la 5.x el proveedor ya no registra los *resource providers*: lista explícita) e instancia CAF
   `002` (los nombres globales con `001` siguen ocupados por la capa base de la 14 A). **Dos
   presupuestos:** el de la fase (10 €, grupo de recursos, el que lee el barrido) y el de la capa
   base (1 €, suscripción, filtrado por la etiqueta `layer = base`), con avisos al 50, 90 y 100 %.
   Es el patrón de Azure y GCP. **En AWS no se puede** (13.3, 20-12-2026): la cuenta del plan Free
   no puede activar etiquetas de asignación de costes y el presupuesto `base` no vería gasto; se
   quita y la capa base se mide en Cost Explorer por servicio ([plan](plan-fases.md#presupuesto-despliegues)).
   **Al fusionar la PR #42**, la carpeta principal (estado local de la 14 A, workspace `creditos`)
   necesita un `backend_override.tf` con `backend "local" {}` antes de cualquier `terraform`
   (detalle en `docs/fase-14-b-azure-personal.md`).
4. ~~Esta sesión actualiza este doc con lo que decidan las otras y cierra el checkpoint cuando las
   tres tengan su capa base.~~ **Cerrado el 20-12-2026** con la 13.1, la 14 B.1 y la 15.1 hechas.
   Desde aquí, cada fase sigue en su sesión y su PR (#40, #42 y #41). Lo común que surja (docs
   compartidos, decisiones entre nubes) va a una rama de coordinación nueva desde `main`.

## Preguntas y respuestas

En [preguntas-y-respuestas.md](preguntas-y-respuestas.md#fase-13-s).
