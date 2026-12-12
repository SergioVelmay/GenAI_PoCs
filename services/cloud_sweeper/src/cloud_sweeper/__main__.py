"""Barrido desde la CLI: inventario al cerrar una sesión y simulacro (o borrado) local.

Uso (Azure, con la CLI aislada y `az account show` comprobado):
    uv run python -m cloud_sweeper                        # simulacro: qué borraría y por qué
    uv run python -m cloud_sweeper --apply                # borra lo caducado (pide confirmación)
    uv run python -m cloud_sweeper --kill-ratio 0.05      # simula el modo presupuesto

La suscripción sale de `az account show` (o de SWEEPER__SUBSCRIPTION_ID). No imprime IDs.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime

from cloud_sweeper.policy import LAYER_TAG
from cloud_sweeper.sweep import SweepReport, sweep


def _subscription() -> str:
    if value := os.environ.get("SWEEPER__SUBSCRIPTION_ID"):
        return value
    az = "az.cmd" if sys.platform == "win32" else "az"
    result = subprocess.run(
        [az, "account", "show", "--query", "id", "-o", "tsv"],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def render(report: SweepReport) -> str:
    lines = [
        f"modo: {'BORRADO' if report.apply else 'simulacro'} · presupuesto superado: "
        f"{'sí' if report.budget_exceeded else 'no'} (gasto/presupuesto: {report.spend_ratio})",
        "",
        "| Recurso | Tipo | Capa | Decisión | Motivo |",
        "|---|---|---|---|---|",
    ]
    for d in sorted(report.decisions, key=lambda d: (not d.delete, d.reason, d.resource.name)):
        layer = {k.lower(): v for k, v in d.resource.tags.items()}.get(LAYER_TAG, "—")
        verdict = "borrar" if d.delete else "se queda"
        lines.append(
            f"| {d.resource.name} | {d.resource.type} | {layer} | {verdict} | {d.reason} |"
        )
    lines += ["", json.dumps(report.summary(), ensure_ascii=False, indent=2)]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--resource-group", default="rg-genaipocs-dev")
    parser.add_argument("--budget", default="budget-genaipocs-dev")
    parser.add_argument("--kill-ratio", type=float, default=0.9)
    parser.add_argument("--apply", action="store_true", help="borra de verdad (pide confirmar)")
    args = parser.parse_args(argv)

    # Import tardío: los tests de la regla no necesitan azure-identity.
    from azure.identity import AzureCliCredential

    from cloud_sweeper.azure import ArmBudget, ArmInventory

    credential = AzureCliCredential()
    subscription = _subscription()
    inventory = ArmInventory(
        subscription_id=subscription, resource_group=args.resource_group, credential=credential
    )
    budget = ArmBudget(
        subscription_id=subscription,
        resource_group=args.resource_group,
        budget_name=args.budget,
        credential=credential,
    )
    now = datetime.now(UTC)
    plan = sweep(inventory, budget, now=now, kill_ratio=args.kill_ratio, apply=False)
    print(render(plan))
    if not args.apply or not plan.to_delete:
        return 0
    answer = input(f"\n¿Borrar {len(plan.to_delete)} recursos? Escribe 'borrar': ")
    if answer.strip() != "borrar":
        print("Cancelado.")
        return 1
    done = sweep(
        inventory,
        budget,
        now=now,
        kill_ratio=args.kill_ratio,
        apply=True,
        wait=lambda: time.sleep(60),
    )
    print(json.dumps(done.summary(), ensure_ascii=False, indent=2))
    return 0 if not done.refused else 2


if __name__ == "__main__":
    raise SystemExit(main())
