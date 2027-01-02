# VPC de los servicios: por ella llega Cloud Run (salida directa a la VPC, sin conector) a lo que no
# tiene API pública: Memorystore (10.G2) y AlloyDB (15.6), los dos con un endpoint de Private Service
# Connect en esta subred. Una sola red: un servicio de Cloud Run solo puede conectarse a una.
#
#   Azure: VNet del entorno de Container Apps + private endpoint
#   AWS:   VPC de ECS + grupo de seguridad (Aurora y ElastiCache viven dentro de la VPC)
#   GCP:   VPC + Direct VPC egress + endpoint PSC
#
# Coste: 0 €. La red, la subred y la salida directa no se facturan; el endpoint, sí (va con la base de
# datos). Por eso es capa base y tiene su propio interruptor: al borrar un servicio, Cloud Run
# retiene un rato las IP de la subred y destruir la red en cada sesión fallaría.

locals {
  services_vpc = var.services_vpc_enabled || var.memorystore_enabled ? 1 : 0
}

resource "google_compute_network" "scale" {
  count = local.services_vpc

  name                    = "${local.name}-scale"
  auto_create_subnetworks = false
  description             = "VPC de los servicios: Memorystore y AlloyDB por PSC."

  depends_on = [google_project_service.enabled]
}

resource "google_compute_subnetwork" "scale" {
  count = local.services_vpc

  name          = "${local.name}-scale-${var.region}"
  network       = google_compute_network.scale[0].id
  region        = var.region
  ip_cidr_range = var.memorystore_subnet_cidr
  # Las APIs de Google desde la subred sin IP pública (p. ej. el token de IAM desde una VM).
  private_ip_google_access = true
}
