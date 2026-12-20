# Fase 0.G2, cimientos de GCP: APIs del proyecto, presupuesto e identidades sin claves.
# Coste en reposo 0 $: habilitar APIs, presupuestos, cuentas de servicio y pools de
# federación no se factura. Lo que tenga coste por hora llegará detrás de `*_enabled = false`.
#
# El proyecto no lo crea Terraform: se crea con gcloud y se vincula a la cuenta de facturación
# antes del primer apply, junto con el bucket del estado (docs/fase-15-gcp.md, 15.1). Es el
# equivalente del grupo de recursos de Azure, pero más fuerte: facturación, cuotas, APIs e IAM
# cuelgan de él.

locals {
  name = "${var.project}-${var.environment}"

  # Capas de la limpieza (14 A.9, aquí desde la 15.1): `default_labels` del provider pone la capa
  # base en todo; lo que cobra solo por existir lleva `labels = local.ephemeral_labels` (la
  # etiqueta del recurso manda sobre la del provider) y el barrido lo borra al caducar.
  labels = {
    project     = var.project
    environment = var.environment
    managed_by  = "terraform"
    layer       = "base"
  }

  ephemeral_labels = merge(
    local.labels,
    { layer = "ephemeral" },
    var.ephemeral_expires_on == "" ? {} : { expires_on = var.ephemeral_expires_on },
  )
}

data "google_project" "current" {}

# ---------- APIs ----------
# En AWS y Azure los servicios están "encendidos" por cuenta o suscripción; en GCP, cada API se
# habilita por proyecto. Es también un control de seguridad: lo que no está habilitado no se usa.

resource "google_project_service" "enabled" {
  for_each = var.services

  service = each.value
  # Al destruir el módulo no se apagan: otras piezas (o la consola) pueden depender de ellas, y
  # deshabilitar una API puede borrar recursos que no gestiona Terraform.
  disable_on_destroy         = false
  disable_dependent_services = false
}
