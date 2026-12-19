# Fase 13.1: plan simulado (sin credenciales, sin red, sin coste) de los presupuestos de la capa
# base y del gasto total, en bruto y en USD convertidos desde euros.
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

run "two_gross_budgets_in_usd_from_euros" {
  command = plan

  assert {
    condition     = toset(keys(aws_budgets_budget.this)) == toset(["monthly", "base"])
    error_message = "Dos presupuestos: el total (monthly) y el de la capa base."
  }

  assert {
    condition     = aws_budgets_budget.this["monthly"].limit_amount == "28.57" && aws_budgets_budget.this["base"].limit_amount == "1.10"
    error_message = "26 € y 1 € a 0,91 €/$ son 28,57 $ y 1,10 $."
  }

  assert {
    condition     = alltrue([for b in aws_budgets_budget.this : one(b.cost_types).include_credit == false && one(b.cost_types).include_refund == false])
    error_message = "En bruto: con el crédito del plan Free el neto es 0 y las alertas no saltarían."
  }

  assert {
    condition     = one(aws_budgets_budget.this["base"].cost_filter).name == "TagKeyValue" && tolist(one(aws_budgets_budget.this["base"].cost_filter).values) == tolist(["user:layer$base"])
    error_message = "El presupuesto base filtra por la etiqueta layer = base."
  }

  assert {
    condition     = length(aws_budgets_budget.this["monthly"].cost_filter) == 0
    error_message = "El presupuesto total no filtra nada."
  }

  assert {
    condition     = length(aws_budgets_budget.this["base"].notification) == 4
    error_message = "Alertas al 50, 90 y 100 % del gasto real y al 100 % de la previsión."
  }

  assert {
    condition     = length(aws_ce_cost_allocation_tag.layer) == 0
    error_message = "La etiqueta de asignación de costes va en un segundo apply (AWS tiene que haberla visto antes)."
  }
}

run "cost_allocation_tag_on_demand" {
  command = plan

  variables {
    cost_allocation_tags_enabled = true
  }

  assert {
    condition     = aws_ce_cost_allocation_tag.layer[0].tag_key == "layer" && aws_ce_cost_allocation_tag.layer[0].status == "Active"
    error_message = "cost_allocation_tags_enabled activa la etiqueta layer."
  }
}
