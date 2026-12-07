"""Evaluación continua del booking agent en Foundry (pasada 12.P5).

Equivalente en Azure del `online_eval.tf` de AWS y GCP: `azurerm` no modela las reglas de
evaluación (son del plano de datos del proyecto), así que van por SDK, desde la misma
especificación (`evals/online/booking-agent.yaml`):

1. Una evaluación de OpenAI Evals (`evals.create`, escenario `responses`) con un evaluador
   predefinido por criterio. Las evaluaciones no se editan: si la especificación cambia, se crea
   otra (su huella va en `metadata`) y la regla pasa a apuntar a ella.
2. La regla `evaluation_rules.create_or_update` (evento `responseCompleted`, filtro por agente,
   muestreo y tope por hora), idempotente por id.

Uso:
    uv run python scripts/provision_foundry_online_eval.py           # dry-run: imprime los cuerpos
    uv run python scripts/provision_foundry_online_eval.py --apply   # crea o actualiza (nube)

Requiere `FOUNDRY_IQ__PROJECT_ENDPOINT`, el agente publicado
(`provision_foundry_agent.py --apply`), el juez desplegado (`AZURE_OPENAI__JUDGE_DEPLOYMENT`) y
*Foundry User* para la identidad del proyecto (`online_eval_enabled`, Terraform). Coste: tokens
del juez por evaluación, con el tope por hora de la especificación.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from genaipocs_core.config import get_settings
from rag_evals.llmops.online_eval import (
    SPEC_PATH,
    azure_eval,
    azure_rule,
    load_spec,
    provision_azure,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--spec", type=Path, default=SPEC_PATH)
    parser.add_argument("--apply", action="store_true", help="Ejecuta en la nube (con coste)")
    args = parser.parse_args()
    settings = get_settings()
    spec = load_spec(args.spec)
    judge = settings.azure_openai.judge_deployment

    if not args.apply:
        print("# evals.create")
        print(json.dumps(azure_eval(spec, judge), indent=2, ensure_ascii=False))
        print(f"# evaluation_rules.create_or_update(id={spec.name!r})")
        print(json.dumps(azure_rule(spec, "<id de la evaluación>"), indent=2, ensure_ascii=False))
        print("Dry-run: nada creado. Con --apply se crea o actualiza en Foundry.")
        return

    endpoint = settings.foundry_iq.project_endpoint
    if not endpoint:
        raise SystemExit("Falta FOUNDRY_IQ__PROJECT_ENDPOINT.")
    from azure.ai.projects import AIProjectClient
    from azure.identity import DefaultAzureCredential

    with (
        DefaultAzureCredential() as credential,
        AIProjectClient(endpoint=endpoint, credential=credential) as project,
        project.get_openai_client() as openai_client,
    ):
        eval_id, created = provision_azure(
            spec,
            evals=openai_client.evals,
            rules=project.evaluation_rules,
            judge_deployment=judge,
        )
    print(f"Evaluación {eval_id} ({'creada' if created else 'ya existía'}).")
    print(f"Regla {spec.name} apuntando a ella (creada o actualizada).")


if __name__ == "__main__":
    main()
