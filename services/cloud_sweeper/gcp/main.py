"""Entrada de Cloud Run functions del barrido de GCP (fase 15.2): solo el cableado.

Terraform empaqueta este fichero con `cloud_sweeper/` y `requirements.txt` en un zip
(`infra/terraform/gcp/sweeper.tf`); el runtime de Python añade el Functions Framework y llama a
`sweeper(request)`. La lógica está en `cloud_sweeper.gcp_http`, tipada y probada.
"""

import logging

from cloud_sweeper.gcp_http import function_entry

# Cloud Logging recoge la salida estándar: el resumen de cada pasada, con nivel INFO. `force`
# porque el runtime ya deja el logging configurado y, sin él, basicConfig no hace nada y el
# resumen no llega a los logs (medido en la 15.2: peticiones 200 sin ninguna línea del barrido).
logging.basicConfig(level=logging.INFO, format="%(message)s", force=True)
logging.getLogger("httpx").setLevel(logging.WARNING)

sweeper = function_entry
