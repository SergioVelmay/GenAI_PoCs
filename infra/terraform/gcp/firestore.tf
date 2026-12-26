# Fase 15.3: Firestore como base vectorial sin coste de la capa base.
#
#   Azure                       AWS                       GCP
#   Cosmos DB (DiskANN)         S3 Vectors                Firestore (índice vectorial flat)
#   capacidad o serverless      por GB y consulta         capa gratuita diaria en (default)
#
# La base (default) es la única con capa gratuita (1 GiB, 50 000 lecturas, 20 000 escrituras y
# 20 000 borrados al día) y solo hay una por proyecto. Una consulta KNN cobra una lectura por cada
# 100 entradas del índice que recorre: con ~130 chunks, 2 lecturas por búsqueda. Agent Retrieval,
# Vector Search y RAG Engine siguen en la capa efímera.
#
# El adaptador (genaipocs_core/adapters/gcp_firestore.py) guarda en `facets` una clave por
# combinación de filtros con la ACL, así que basta un índice: `facets` (array-contains) + el
# vector. Sin él, `findNearest` con filtro da FAILED_PRECONDITION.

locals {
  firestore            = var.firestore_enabled ? 1 : 0
  firestore_collection = "knowledge"
  # Las mismas dimensiones que el indexer (EMBEDDING_DIMENSIONS) y que Azure y AWS.
  firestore_dimension = 1024
}

resource "google_firestore_database" "default" {
  count = local.firestore

  name             = "(default)"
  location_id      = var.region
  type             = "FIRESTORE_NATIVE"
  database_edition = "STANDARD"
  # Sin protección ni copia al destruir: el contenido se regenera con el indexer.
  delete_protection_state = "DELETE_PROTECTION_DISABLED"
  deletion_policy         = "DELETE"

  depends_on = [google_project_service.enabled]
}

resource "google_firestore_index" "knowledge_vectors" {
  count = local.firestore

  database    = google_firestore_database.default[0].name
  collection  = local.firestore_collection
  query_scope = "COLLECTION"

  fields {
    field_path   = "facets"
    array_config = "CONTAINS"
  }
  # Firestore añade __name__ a los índices compuestos; declararlo evita un cambio en cada plan.
  fields {
    field_path = "__name__"
    order      = "ASCENDING"
  }
  fields {
    field_path = "embedding"
    vector_config {
      dimension = local.firestore_dimension
      flat {}
    }
  }
}

# Leer y escribir documentos (equivalente de "Cosmos DB Built-in Data Contributor" en Azure y de
# s3vectors:PutVectors/QueryVectors en AWS). Sin permisos de administración de la base.
resource "google_project_iam_member" "app_firestore" {
  count = local.firestore

  project = var.project_id
  role    = "roles/datastore.user"
  member  = google_service_account.app.member
}
