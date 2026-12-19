# Guardarraíl de coste: presupuestos del proyecto con alertas por correo y aviso por Pub/Sub.
# Igual que en AWS y Azure, avisan pero no cortan el gasto: quien actúa es el barrido (15.2), que
# se suscribe al tema y borra la capa efímera por encima del 90 % del presupuesto de la fase.
#
#   Azure                               AWS                          GCP
#   consumption budget + action group   aws_budgets_budget + SNS     google_billing_budget + Pub/Sub
#
# Dos presupuestos (checkpoint S→13, 15.1):
# - mensual (mes natural): la capa sin coste, 1 € por periodo. Salta también con lo efímero de una
#   sesión: es el aviso de que el mes ya no es gratis;
# - de la fase (periodo propio): capa base + efímera, 11 € (1 + 10), el que vigila el barrido.

resource "google_monitoring_notification_channel" "budget_email" {
  display_name = "${local.name}-budget"
  type         = "email"
  labels = {
    email_address = var.budget_email
  }

  depends_on = [google_project_service.enabled]
}

# Tema de los avisos de los presupuestos. Pub/Sub no cobra por un tema sin tráfico; los avisos
# llegan varias veces al día (el primero puede tardar horas) con costAmount y budgetAmount.
resource "google_pubsub_topic" "budget_alerts" {
  name = "billing.budget-alerts"

  depends_on = [google_project_service.enabled]
}

# Cloud Billing publica con esta cuenta de sistema: la consola le da el rol al vincular el tema;
# por API hay que dárselo (sin él, el presupuesto se crea pero los avisos no llegan).
resource "google_pubsub_topic_iam_member" "budget_alerts_publisher" {
  topic  = google_pubsub_topic.budget_alerts.id
  role   = "roles/pubsub.publisher"
  member = "serviceAccount:billing-budget-alert@system.gserviceaccount.com"
}

resource "google_billing_budget" "monthly" {
  billing_account = var.billing_account
  display_name    = "${local.name}-monthly"

  budget_filter {
    projects = ["projects/${data.google_project.current.number}"]
    # Clave con la cuenta de prueba: por defecto el presupuesto mide el gasto NETO de créditos y,
    # mientras queden créditos, el gasto neto es 0 y ninguna alerta salta. Se mide el bruto.
    credit_types_treatment = "EXCLUDE_ALL_CREDITS"
    calendar_period        = "MONTH"
  }

  amount {
    specified_amount {
      # Sin currency_code: se usa la moneda de la cuenta de facturación (si no coincide, la API
      # rechaza el presupuesto).
      units = tostring(var.budget_limit)
    }
  }

  dynamic "threshold_rules" {
    for_each = toset(var.budget_alert_thresholds)
    content {
      threshold_percent = threshold_rules.value / 100
      spend_basis       = "CURRENT_SPEND"
    }
  }

  threshold_rules {
    threshold_percent = 1.0
    spend_basis       = "FORECASTED_SPEND"
  }

  all_updates_rule {
    monitoring_notification_channels = [google_monitoring_notification_channel.budget_email.id]
    pubsub_topic                     = google_pubsub_topic.budget_alerts.id
    schema_version                   = "1.0"
    # Además, los administradores de facturación reciben el correo por defecto.
    disable_default_iam_recipients = false
  }

  depends_on = [google_project_service.enabled, google_pubsub_topic_iam_member.budget_alerts_publisher]
}

resource "google_billing_budget" "phase" {
  count = var.phase_budget == null ? 0 : 1

  billing_account = var.billing_account
  display_name    = "${local.name}-phase"

  budget_filter {
    projects               = ["projects/${data.google_project.current.number}"]
    credit_types_treatment = "EXCLUDE_ALL_CREDITS"

    custom_period {
      start_date {
        year  = tonumber(split("-", var.phase_budget.start_date)[0])
        month = tonumber(split("-", var.phase_budget.start_date)[1])
        day   = tonumber(split("-", var.phase_budget.start_date)[2])
      }
      end_date {
        year  = tonumber(split("-", var.phase_budget.end_date)[0])
        month = tonumber(split("-", var.phase_budget.end_date)[1])
        day   = tonumber(split("-", var.phase_budget.end_date)[2])
      }
    }
  }

  amount {
    specified_amount {
      units = tostring(var.phase_budget.limit)
    }
  }

  # El 90 % es el umbral del barrido (SWEEPER__KILL_RATIO): el correo llega a la vez que actúa.
  dynamic "threshold_rules" {
    for_each = toset([50, 90, 100])
    content {
      threshold_percent = threshold_rules.value / 100
      spend_basis       = "CURRENT_SPEND"
    }
  }

  all_updates_rule {
    monitoring_notification_channels = [google_monitoring_notification_channel.budget_email.id]
    pubsub_topic                     = google_pubsub_topic.budget_alerts.id
    schema_version                   = "1.0"
    disable_default_iam_recipients   = false
  }

  depends_on = [google_project_service.enabled, google_pubsub_topic_iam_member.budget_alerts_publisher]
}
