# Fase 13.1: plan simulado (sin credenciales, sin red, sin coste) del presupuesto del gasto total,
# en bruto y en USD convertido desde euros. Sin presupuesto de la capa base desde la 13.3: la
# etiqueta de costes no se puede activar en una cuenta miembro de una organización.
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
}

variables {
  budget_email = "alertas@genaipocs.example"
}

run "one_gross_budget_in_usd_from_euros" {
  command = plan

  assert {
    condition     = keys(aws_budgets_budget.this) == ["monthly"]
    error_message = "Un solo presupuesto: el total (monthly); el de la capa base se quitó en la 13.3."
  }

  assert {
    condition     = aws_budgets_budget.this["monthly"].limit_amount == "35.16"
    error_message = "32 € a 0,91 €/$ son 35,16 $."
  }

  assert {
    condition     = one(aws_budgets_budget.this["monthly"].cost_types).include_credit == false && one(aws_budgets_budget.this["monthly"].cost_types).include_refund == false
    error_message = "En bruto: con el crédito del plan Free el neto es 0 y las alertas no saltarían."
  }

  assert {
    condition     = length(aws_budgets_budget.this["monthly"].cost_filter) == 0
    error_message = "El presupuesto total no filtra nada."
  }

  assert {
    condition     = length(aws_budgets_budget.this["monthly"].notification) == 4
    error_message = "Alertas al 50, 90 y 100 % del gasto real y al 100 % de la previsión."
  }
}
