# Pasada 4.P3, carril B de retrieval en GCP: AlloyDB for PostgreSQL con ScaNN para `PgRetrieval`
# (RETRIEVAL__BACKEND=pgvector, POSTGRES__VECTOR_INDEX=scann). Desactivado por defecto
# (vector_db_enabled = false). **Coste por horas aunque no se use**: primaria zonal de 2 vCPU y
# 16 GiB (del orden de 0,3 $/h, ~220 $/mes) más el almacenamiento: solo efímero (apply → probar
# → destroy). Alternativa: `vector_db_subscription = "TRIAL"` (un clúster de prueba gratis 30 días
# por proyecto, 8 vCPU).
#
# - Private Service Connect en lugar de *private services access*: no hace falta reservar rangos
#   ni emparejar la VPC (Google lo recomienda junto a la IP pública).
# - IP pública solo para `vector_db_client_cidr` y TLS obligatorio (`ENCRYPTED_ONLY`): conexión
#   directa sin Auth Proxy, como en Aurora y Flexible Server. Exige `password.enforce_complexity`.
# - Desde Cloud Run (15.6): endpoint PSC en la VPC de los servicios (network.tf), con IP privada. Cobra
#   por horas (0,01 $/h), también con el clúster de prueba.
# - Solo IAM: `alloydb.iam_authentication`; la contraseña es el token OAuth de la identidad
#   (adapters/postgres/auth.py). Los `developer_members` entran como `alloydbsuperuser` (migraciones
#   e índice ScaNN); la cuenta de la app, sin roles de base de datos: los `GRANT` sobre las tablas
#   se dan tras la migración (ver pendientes).
# - AlloyDB crea la base de datos `postgres`; la de la app no tiene recurso en el provider
#   (POSTGRES__DATABASE=postgres o `CREATE DATABASE genaipocs`).

locals {
  vector_db = var.vector_db_enabled ? 1 : 0
  # `user:ana@example.com` → `ana@example.com` (usuario IAM de AlloyDB = el correo).
  vector_db_developers = [
    for member in var.developer_members : trimprefix(member, "user:") if startswith(member, "user:")
  ]
}

resource "google_alloydb_cluster" "vector_db" {
  count               = local.vector_db
  cluster_id          = "${local.name}-vector-db"
  location            = var.region
  database_version    = "POSTGRES_17"
  subscription_type   = var.vector_db_subscription
  deletion_protection = false                  # Efímero: los datos se regeneran con la ingesta.
  labels              = local.ephemeral_labels # El barrido lo borra al caducar.

  psc_config {
    psc_enabled = true
  }

  depends_on = [google_project_service.enabled]
}

resource "google_alloydb_instance" "vector_db" {
  count             = local.vector_db
  cluster           = google_alloydb_cluster.vector_db[0].name
  instance_id       = "${local.name}-vector-db-1"
  instance_type     = "PRIMARY"
  availability_type = "ZONAL"
  labels            = local.ephemeral_labels # La instancia es lo que cobra por horas.

  machine_config {
    cpu_count = var.vector_db_subscription == "TRIAL" ? 8 : 2
  }

  database_flags = {
    "alloydb.iam_authentication"  = "on"
    "password.enforce_complexity" = "on" # Requisito de la IP pública.
  }

  network_config {
    enable_public_ip = true
    authorized_external_networks {
      cidr_range = var.vector_db_client_cidr
    }
  }

  client_connection_config {
    require_connectors = false # Conexión directa con asyncpg, sin Auth Proxy.
    ssl_config {
      ssl_mode = "ENCRYPTED_ONLY"
    }
  }

  psc_instance_config {
    allowed_consumer_projects = [data.google_project.current.number]
  }

  lifecycle {
    precondition {
      condition     = can(cidrhost(var.vector_db_client_cidr, 0)) && var.vector_db_client_cidr != "0.0.0.0/0"
      error_message = "vector_db_client_cidr debe ser tu IP pública con máscara (p. ej. 203.0.113.7/32), nunca 0.0.0.0/0."
    }
  }
}

# Endpoint PSC: la IP privada por la que entran los servicios de Cloud Run. Sin la VPC no se crea.
locals {
  vector_db_endpoint = var.vector_db_enabled && var.services_vpc_enabled ? 1 : 0
}

resource "google_compute_address" "vector_db" {
  count = local.vector_db_endpoint

  name         = "${local.name}-vector-db"
  region       = var.region
  subnetwork   = google_compute_subnetwork.scale[0].id
  address_type = "INTERNAL" # Una IP interna no se factura: capa base.
}

resource "google_compute_forwarding_rule" "vector_db" {
  count = local.vector_db_endpoint

  name       = "${local.name}-vector-db"
  region     = var.region
  network    = google_compute_network.scale[0].id
  ip_address = google_compute_address.vector_db[0].id
  target     = google_alloydb_instance.vector_db[0].psc_instance_config[0].service_attachment_link
  # Vacío = endpoint de Private Service Connect, no un balanceador.
  load_balancing_scheme = ""
  labels                = local.ephemeral_labels
}

# Usuarios IAM: el de la app, sin roles (GRANT tras la migración), y los desarrolladores como
# superusuarios de AlloyDB (crean extensiones e índices).
resource "google_alloydb_user" "app" {
  count     = local.vector_db
  cluster   = google_alloydb_cluster.vector_db[0].name
  user_id   = trimsuffix(google_service_account.app.email, ".gserviceaccount.com")
  user_type = "ALLOYDB_IAM_USER"

  depends_on = [google_alloydb_instance.vector_db]
}

resource "google_alloydb_user" "developers" {
  for_each       = toset(var.vector_db_enabled ? local.vector_db_developers : [])
  cluster        = google_alloydb_cluster.vector_db[0].name
  user_id        = each.value
  user_type      = "ALLOYDB_IAM_USER"
  database_roles = ["alloydbsuperuser"]

  depends_on = [google_alloydb_instance.vector_db]
}

# Entrar con IAM: `alloydb.instances.login` (databaseUser) y consumir la API (serviceUsageConsumer).
# Claves fijas (`app`, el miembro del desarrollador): el correo de la cuenta de servicio no se conoce
# en el plan de un proyecto nuevo y `for_each` no admite claves desconocidas.
locals {
  vector_db_login_members = merge(
    { app = google_service_account.app.member },
    { for member in var.developer_members : member => member },
  )
  vector_db_login = var.vector_db_enabled ? {
    for pair in setproduct(
      keys(local.vector_db_login_members),
      ["roles/alloydb.databaseUser", "roles/serviceusage.serviceUsageConsumer"],
    ) : "${pair[0]}|${pair[1]}" => { member = local.vector_db_login_members[pair[0]], role = pair[1] }
  } : {}
}

resource "google_project_iam_member" "vector_db_login" {
  for_each = local.vector_db_login
  project  = var.project_id
  member   = each.value.member
  role     = each.value.role
}
