# Redes que llegan a los endpoints públicos mientras se prueba (14 B.8b). `client_cidrs` les da nombre
# (casa, movil) y vale para todos los servicios; las variables de cada uno se conservan y se suman.
locals {
  cosmos_cidrs = distinct(concat(compact([var.cosmos_client_cidr]), var.cosmos_extra_client_cidrs, values(var.client_cidrs)))
  search_cidrs = distinct(concat(var.search_allowed_cidrs, values(var.client_cidrs)))

  # Con nombre: PostgreSQL y Container Apps lo muestran en cada regla.
  vector_db_cidrs = merge(
    var.vector_db_client_cidr == "" ? {} : { client = var.vector_db_client_cidr },
    { for index, cidr in var.vector_db_extra_client_cidrs : "client-${index}" => cidr },
    var.client_cidrs,
  )
  ingress_cidrs = merge(
    { for index, cidr in var.container_apps_allowed_cidrs : "allow-${index}" => cidr },
    var.client_cidrs,
  )
}
