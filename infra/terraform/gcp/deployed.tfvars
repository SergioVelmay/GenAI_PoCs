# Fase 15.5: lo desplegado en la capa base de GCP. Lo usan la CI y quien aplica en local:
#
#   terraform plan -var-file=deployed.tfvars -out=tfplan
#
# Solo lo que difiere del valor por defecto y nada personal: el repositorio es público y un test lo
# comprueba. El proyecto, la facturación y los correos van en terraform.tfvars (ignorado por Git) o
# en los secretos de la CI. Lo efímero no va aquí: se enciende en local, con su ephemeral_expires_on.
# Desplegar una imagen nueva es cambiar su digest en una PR.

# ---------- Costes ----------

phase_budget = {
  limit      = 11
  start_date = "2026-12-19"
  end_date   = "2027-03-31"
}

sweeper_enabled = true
sweeper_apply   = true # borrado real de lo efímero desde el 01-01-2027

# ---------- Servicios (imágenes gcp- de GHCR, por digest) ----------

observability_enabled = true
firestore_enabled     = true

retrieval_enabled = true
retrieval_image   = "ghcr.io/sergiovelmay/genaipocs-retrieval@sha256:9ca389d0c5938fd28fb23105558b59ecb1d6c4cbbc349286f7db8bb0f6c65b5a" # gcp-sha-e0eaee4

edge_enabled = true
edge_image   = "ghcr.io/sergiovelmay/genaipocs-edge-api@sha256:869364f1999159fa786f671479b0f40c739a21f390eede98b84f562c99043904"

mcp_services_enabled = true
mcp_image            = "ghcr.io/sergiovelmay/genaipocs-mcp-servers@sha256:12d03e3b81e287cd31d663bb2e48bd748f4f690968649dddc980113ef795e71c" # gcp-sha-416a965

a2a_enabled     = true
a2a_specialists = ["knowledge"]
a2a_image       = "ghcr.io/sergiovelmay/genaipocs-agents@sha256:326bb8d9614e6213578d72f513076cfaac7b78d3a2ba076166ac3296602bea9e" # gcp-sha-416a965
