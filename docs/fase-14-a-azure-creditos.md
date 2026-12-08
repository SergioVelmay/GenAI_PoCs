# Fase 14 A · Azure con créditos: recorrido de los pendientes

**Objetivo:** validar en Azure real lo que hasta ahora se había probado con dobles y emuladores
(los pendientes de Azure de las fases 2–12 y de la pasada P) y **medir lo que cuesta**: el coste
pasivo de cada recurso (por existir) y el activo (por uso). Con esa tabla se decide qué se crea y se
borra en cada sesión de las fases 13, 14 B y 15. Va antes de la 13 y usa una suscripción con
créditos, fuera de las cuentas personales. Rama `fase/14-a`.

| Subfase | Commit | Qué |
|---|---|---|
| 14 A.1 | (este) | Suscripción con créditos, perfil de `az` propio, estado de Terraform separado por workspace, capa base de coste 0 y presupuesto |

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

## 3. Tabla de costes de Azure

Se rellena en cada subfase con Cost Management (los datos tardan 8–24 h). **Pasivo** = por día,
solo por existir; **activo** = por operación.

| Recurso | Pasivo (€/día) | Activo | Fuente | Decisión para 13, 14 B y 15 |
|---|---|---|---|---|
| Grupo de recursos, presupuesto, roles | 0 | — | Precio público | Capa base |
| Service Bus Basic | 0 | Por millón de operaciones | Precio público (pendiente de medir) | Capa base |
| Storage LRS (vacío) | ~0 | Por GB y por operación | Precio público (pendiente de medir) | Capa base |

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

## 6. Pendiente con coste

Los pendientes de Azure de cada fase están en [pendientes-cloud.md](pendientes-cloud.md); esta fase
los va cerrando por subfase.

## 7. Preguntas y respuestas

[Fase 14 A en preguntas y respuestas](preguntas-y-respuestas.md#fase-14-a) (se añade al cerrar la
fase).
