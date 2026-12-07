# Pasada 3.P3, parsing gestionado en AWS: proyecto de Bedrock Data Automation para el parser del
# indexer (DOCUMENTS__PARSER=aws, `adapters/bedrock_data_automation.py`).
#
#   Azure                               AWS                                   GCP
#   Document Intelligence (layout)      Bedrock Data Automation (proyecto)    Document AI Layout Parser
#   cuenta FormRecognizer F0            type = SYNC, salida estándar MD       procesador en `eu`
#
# Proyecto SYNC: el adaptador usa InvokeDataAutomation (bytes en la petición, JSON en la
# respuesta). Salida estándar con granularidad DOCUMENT y ELEMENT, texto en MARKDOWN, sin
# bounding boxes, sin ficheros adicionales y **sin campos generativos** (resumen y descripción
# de figuras: cobran aparte y no se indexan). Desactivado por defecto (document_parsing_enabled).
#
# Coste: sin coste fijo; 0,010 $ por página de salida estándar. La invocación pasa por el perfil
# `eu.data-automation-v1` (CRIS dentro de la UE): el permiso cubre ese perfil en todas las
# regiones de la UE a las que puede enrutar. Política gestionada para adjuntarla al rol del
# worker del indexer en la fase 13, como `indexer_worker` de main.tf.

locals {
  document_parsing = var.document_parsing_enabled ? 1 : 0
  # Regiones a las que enruta el perfil `eu.` desde eu-west-1 y eu-central-1 (bda-cris.html).
  bda_eu_regions     = ["eu-central-1", "eu-north-1", "eu-south-1", "eu-south-2", "eu-west-1", "eu-west-3"]
  bda_profile_arn    = "arn:aws:bedrock:${var.region}:${data.aws_caller_identity.current.account_id}:data-automation-profile/eu.data-automation-v1"
  bda_profile_routes = [for r in local.bda_eu_regions : "arn:aws:bedrock:${r}:${data.aws_caller_identity.current.account_id}:data-automation-profile/eu.data-automation-v1"]
}

resource "aws_bedrockdataautomation_project" "documents" {
  count       = local.document_parsing
  name        = "${local.name}-documents"
  description = "Parsing de documentos de partners a Markdown antes del troceo (pasada 3.P)."
  type        = "SYNC"

  standard_output_configuration {
    document {
      extraction {
        granularity {
          types = ["DOCUMENT", "ELEMENT"]
        }
        bounding_box {
          state = "DISABLED"
        }
      }
      generative_field {
        state = "DISABLED"
      }
      output_format {
        text_format {
          types = ["MARKDOWN"]
        }
        additional_file_format {
          state = "DISABLED"
        }
      }
    }
  }
}

data "aws_iam_policy_document" "document_parsing" {
  count = local.document_parsing
  statement {
    sid       = "ParseDocuments"
    actions   = ["bedrock:InvokeDataAutomation"]
    resources = concat([aws_bedrockdataautomation_project.documents[0].arn], local.bda_profile_routes)
  }
}

resource "aws_iam_policy" "document_parsing" {
  count  = local.document_parsing
  name   = "${local.name}-document-parsing"
  policy = data.aws_iam_policy_document.document_parsing[0].json
}
