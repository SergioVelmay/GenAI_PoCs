# Pasada 3.P3: plan simulado (sin credenciales, sin red, sin coste) del proyecto de Bedrock Data
# Automation del parser del indexer. `terraform validate` no evalúa los recursos con count = 0.
#
#   terraform test   (en infra/terraform/aws; lo ejecuta la CI)

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "000000000000"
      arn        = "arn:aws:iam::000000000000:user/genaipocs-test"
    }
  }

  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}"
    }
  }

  mock_resource "aws_bedrockdataautomation_project" {
    override_during = plan
    defaults = {
      arn = "arn:aws:bedrock:eu-north-1:000000000000:data-automation-project/test"
    }
  }

  mock_resource "aws_iam_policy" {
    override_during = plan
    defaults = {
      arn = "arn:aws:iam::000000000000:policy/genaipocs-dev-document-parsing"
    }
  }
}

variables {
  budget_email = "alertas@genaipocs.example"
}

run "document_parsing_disabled_by_default" {
  command = plan

  assert {
    condition     = length(aws_bedrockdataautomation_project.documents) == 0 && output.document_parsing == null
    error_message = "Sin document_parsing_enabled no hay proyecto, política ni output."
  }
}

run "sync_project_with_markdown_and_no_generative_fields" {
  command = plan

  variables {
    document_parsing_enabled = true
  }

  assert {
    condition     = aws_bedrockdataautomation_project.documents[0].type == "SYNC"
    error_message = "El adaptador usa InvokeDataAutomation (síncrona): el proyecto debe ser SYNC."
  }

  assert {
    condition = (
      tolist(aws_bedrockdataautomation_project.documents[0].standard_output_configuration[0].document[0].output_format[0].text_format[0].types) == tolist(["MARKDOWN"])
      && aws_bedrockdataautomation_project.documents[0].standard_output_configuration[0].document[0].generative_field[0].state == "DISABLED"
    )
    error_message = "Salida en Markdown y sin campos generativos (cobran aparte y no se indexan)."
  }

  assert {
    condition = (
      output.document_parsing.project_arn == aws_bedrockdataautomation_project.documents[0].arn
      && output.document_parsing.profile_arn == "arn:aws:bedrock:eu-north-1:000000000000:data-automation-profile/eu.data-automation-v1"
      && output.document_parsing.region == "eu-north-1"
    )
    error_message = "Los outputs son las variables DOCUMENTS__BDA_* del .env (perfil de la UE)."
  }

  assert {
    condition     = length(local.bda_profile_routes) == 6 && alltrue([for arn in local.bda_profile_routes : endswith(arn, "/eu.data-automation-v1")])
    error_message = "El permiso cubre el perfil de la UE en las seis regiones a las que enruta, y solo ese."
  }
}
