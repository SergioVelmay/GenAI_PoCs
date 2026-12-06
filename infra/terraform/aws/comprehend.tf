# Pasada 8.P3, PII gestionado en AWS: Amazon Comprehend (DetectPiiEntities) como detector de PII
# del harness (GUARDRAILS__PII=aws). Comprehend no tiene recurso que crear: solo el permiso, que
# se añade a los roles del agente que existan en este despliegue (AgentCore Runtime y workers de
# la cola). Desactivado por defecto (comprehend_pii_enabled = false). Sin coste en reposo: 0,0001 $
# por 100 caracteres, mínimo 300 por llamada.

locals {
  # Claves estáticas (conocidas en el plan) y solo los roles creados.
  comprehend_pii_roles = var.comprehend_pii_enabled ? merge(
    local.agentcore_runtime == 1 ? { agentcore_runtime = aws_iam_role.agentcore_runtime[0].id } : {},
    local.queue_workers == 1 ? { queue_worker_task = aws_iam_role.queue_worker_task[0].id } : {},
  ) : {}
}

# DetectPiiEntities no admite permisos por recurso: el único `resources` válido es "*".
data "aws_iam_policy_document" "comprehend_pii" {
  count = var.comprehend_pii_enabled ? 1 : 0
  statement {
    sid       = "DetectPii"
    actions   = ["comprehend:DetectPiiEntities"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "comprehend_pii" {
  for_each = local.comprehend_pii_roles
  name     = "comprehend-pii"
  role     = each.value
  policy   = data.aws_iam_policy_document.comprehend_pii[0].json
}
