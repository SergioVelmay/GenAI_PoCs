---
applyTo: "infra/terraform/**"
description: "Terraform para AWS, Azure y GCP: validación sin coste y recursos desactivados por defecto."
---

# Terraform (`infra/terraform/{aws,azure,gcp}`)

- Estado local; `terraform.tfvars` ignorado por Git (`*.tfvars`); se versiona la plantilla `terraform.tfvars.example`.
- Todo recurso con coste nuevo va detrás de una variable `*_enabled = false` por defecto (como `foundry_enabled`, `agentcore_enabled`, `mcp_gateway_enabled`, `apim_enabled`, `content_safety_enabled`, `bedrock_guardrail_enabled`, `language_enabled`, `comprehend_pii_enabled`, `model_armor_enabled`, `a2a_enabled`, `case_review_workflow_enabled`, `case_review_enabled`, `memorystore_enabled`, `queue_workers_enabled`, `edge_armor_enabled`, `load_test_enabled`, `observability_enabled`, `bedrock_evals_enabled`, `llmops_enabled`, `online_eval_enabled`, `document_parsing_enabled`, `document_events_enabled`, `event_log_enabled`, `vector_db_enabled`) y con su coste estimado en un comentario.
- Nombres en Azure con la convención CAF `<tipo>-<carga>-<entorno>-<región>-<instancia>` (`aif-genaipocs-dev-swc-001`; Storage sin guiones: `stgenaipocsdevswc001`), calculados en `locals` de `main.tf` (`caf_suffix`, `region_abbr`). Nada de sufijos aleatorios. Antes de un apply con nombres nuevos, comprobar su disponibilidad global (`az storage account check-name`, `az servicebus namespace exists`, `checkNameAvailability` / `checkDomainAvailability`).
  - Si un nombre está ocupado: primero mirar si es nuestro en la papelera (Cognitive Services, Key Vault y APIM retienen el nombre tras borrarlos; `az cognitiveservices account list-deleted` → purgar). Si es de otro, subir `instance` (`002`) para todos los recursos, no solo el que choca, y volver a comprobar.
  - Si alguna vez hace falta un sufijo aleatorio: solo consonantes y dígitos, sin vocales (como las matrículas), para que no forme palabras que parezcan tener significado.
- Azure: el grupo de recursos `rg-<project>-<environment>` lo crea Terraform (con presupuesto asociado); no crearlo a mano. Foundry en `foundry.tf` (cuenta `AIServices` + proyecto + despliegues en serie).
- Antes de cualquier `plan`/`apply` en Azure: `$env:AZURE_CONFIG_DIR = "$env:USERPROFILE\.azure-genaipocs"` (perfil de `az` aislado; el perfil por defecto es de otra organización) y comprobar `az account show`.
- Decisiones de Azure: región `swedencentral`; tiers gratuitos donde no recorten capacidades (Content Safety F0); AI Search **Basic** (~70 €/mes fijo: identidad gestionada, Semantic Ranker, Foundry IQ) y **efímero** (`search_enabled`: se crea al empezar una sesión de trabajo y se borra al terminar; al recrearlo, índice y reindexación según `docs/pendientes-cloud.md`). Recordar a Sergio apagarlo al cerrar cada sesión; presupuesto del grupo de recursos de 100 €/mes con alertas al 50/75/100 % (independiente de los presupuestos de la suscripción). La suscripción tiene recursos de otros proyectos en otros grupos: Terraform solo gestiona lo que está en su estado.
- Validación sin coste (lo mismo que la CI, en cada módulo):
  `terraform fmt -check -recursive` · `terraform init -backend=false -input=false` · `terraform validate`.
  Usar `-check -recursive`, no solo `terraform fmt`: la CI de la 7.4 falló por eso.
  Y `terraform test` (7.G4): `tests/*.tftest.hcl` con `mock_provider` hace un `plan`/`apply` simulado (sin credenciales ni red) con los recursos activados, que `validate` no evalúa con `count = 0`. A los recursos cuyo atributo valida el provider (miembros de IAM, nombres) hay que darles `defaults` realistas en `mock_resource`.
  AWS, además (G→13.3): `terraform test -test-directory=tests-emulator` hace un `apply` y `destroy` **reales** contra el AWS Emulator (`docker compose --profile aws up -d`), con estado en memoria (no toca `terraform.tfstate`) y coste 0. El provider del test lleva todos los endpoints a `127.0.0.1:9297` y un proxy inexistente salvo para `127.0.0.1`: un endpoint que falte falla en local en vez de llegar a AWS. Un servicio nuevo en el módulo exige añadir su endpoint ahí (9.P1: `sfn` y `pipes`; 3.P3: `bedrockdataautomation`; 3.P5: `events`; 4.P3: `rds`, y el emulador valida como AWS: `MasterUsername` solo letras y números). El emulador **aplica IAM** a los roles de servicio (Step Functions, Pipes): un 403 en él suele ser una política que falta. No va en `tests/` para que la CI de Terraform no lo ejecute sin emulador.
- `plan` y `apply` requieren credenciales y **confirmación explícita**; antes, revisar coste y presupuesto (alertas de presupuesto activas). EKS/AKS solo efímeros (`apply` → probar → `destroy`).
  - Repetir `plan` justo antes de cada `apply` y comprobar que solo cambia lo aprobado.
  - Antes del primer `plan` con modelos, comprobar versión y cuota en la región (`az cognitiveservices model list` / `usage list -l swedencentral`): `validate` no lo detecta.
  - Un 401/403 justo después de asignar roles suele ser propagación: esperar unos minutos y repetir.
  - El estado es **local** hasta la fase 14 (backend remoto): no borrar `terraform.tfstate`.
  - Tiers gratuitos: uno por tipo de servicio y suscripción (Sergio ya tiene un AI Search Free en otra carga; Content Safety F0 puede chocar igual). El presupuesto del grupo se suma a los de la suscripción: pueden llegar dos avisos por el mismo gasto.
  - Sergio agrupa en una sola sesión (normalmente de viernes a domingo) todo lo que necesita AI Search u otro recurso efímero, en lugar de encenderlo y apagarlo muchas veces.
  - Coste real: Cost Management (Cost analysis, agrupado por *Meter* y día) / Cost Explorer; los datos tardan 8–24 h. El medidor de la aplicación sirve para cortar, no para informar.
- Entra ID: si se pueden registrar apps se comprueba con `az rest` contra Graph (`authorizationPolicy.allowedToCreateApps`); las App Registrations van como código (`azuread`) en la fase 14, nunca a mano en el tenant.
- Identidades sin secretos (Managed Identity / IAM Roles; OIDC en CI). Nada de claves en variables ni outputs no sensibles.
- Azure Functions con identidad (9.P3, `case_review.tf`): identidad **asignada por el usuario** (los roles existen antes que la app), almacenamiento con `shared_access_key_enabled = false` y conexiones como ajustes `<PREFIJO>__accountName`/`__fullyQualifiedNamespace` + `__credential = managedidentity` + `__clientId` (con identidad, azurerm no escribe `AzureWebJobsStorage`). Un ajuste que lea la app se añade a la vez en Terraform: lo comprueba `services/review_functions/tests/test_infra_contract.py`.
- En `terraform test`, comparar listas con `tolist([...])`: `sort(x) == ["a"]` compara lista con tupla y da `false`.
- Lo que azurerm no gestiona se aprovisiona con scripts idempotentes con dry-run por defecto (`scripts/provision_*.py [--apply]`). Lo mismo en AWS con los temas de MSK Serverless: las APIs de temas (`CreateTopic`, `aws_msk_topic`) son solo de clústeres provisionados, así que van con `scripts/provision_kafka_topics.py` (AdminClient) desde la VPC (3.P7).
- Recursos de vista previa en Azure con `azapi` y versión de API explícita.
- **GCP** (desde la 0.G2): proveedores `google` y `google-beta` (`~> 8.10`; los recursos en preview, con `provider = google-beta`), región `europe-west4`. El proyecto se crea a mano (cuenta de facturación de prueba) y Terraform gestiona lo de dentro.
  - Antes de cualquier `plan`/`apply`: `$env:CLOUDSDK_CONFIG = "$env:USERPROFILE\.gcloud-genaipocs"`, `gcloud config list` y ADC de usuario (`gcloud auth application-default login`). Nunca claves JSON de cuentas de servicio.
  - Cada API se habilita en `var.services` (`google_project_service`, `disable_on_destroy = false`); una API nueva de la pasada se añade ahí, no en el recurso que la usa.
  - El provider lleva `billing_project` + `user_project_override = true`: con ADC de usuario, Billing Budgets devuelve 403 sin ellos.
  - El presupuesto mide el gasto **bruto** (`EXCLUDE_ALL_CREDITS`): con créditos de prueba, el neto es 0 y las alertas no saltarían.
  - Nombres `<project>-<environment>-<pieza>` (`genaipocs-dev-app`); IDs cortos (cuentas de servicio 6–30, pools 4–32). Un pool de federación borrado retiene su ID 30 días.
  - Federación de la CI con condición por IDs numéricos de GitHub (repo y owner) y por `ref` (solo `main`): una PR no obtiene credenciales.
  - Roles de la cuenta de servicio `genaipocs-dev-app`: cada fase añade solo los suyos.
