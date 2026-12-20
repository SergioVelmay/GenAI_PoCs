"""Entrada de Cloud Run functions del barrido de GCP (fase 15.2): solo el cableado.

Terraform empaqueta este fichero con `cloud_sweeper/` y `requirements.txt` en un zip
(`infra/terraform/gcp/sweeper.tf`); el runtime de Python añade el Functions Framework y llama a
`sweeper(request)`. La lógica está en `cloud_sweeper.gcp_http`, tipada y probada.
"""

import logging

from cloud_sweeper.gcp_http import function_entry

# Cloud Logging recoge la salida estándar: el resumen de cada pasada, con nivel INFO.
logging.basicConfig(level=logging.INFO, format="%(message)s")

sweeper = function_entry
