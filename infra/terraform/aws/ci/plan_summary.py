"""Fase 13.2: resumen de un plan de Terraform para la CI de un repositorio público.

    terraform show -json tfplan | python3 ci/plan_summary.py   (en infra/terraform/aws)

Lo llaman `.github/workflows/terraform-aws.yml` y `terraform-gcp.yml` (15.5; `PLAN_MODULE` dice de
qué módulo es el plan). Solo saca la acción y la dirección de cada recurso
que cambia, nunca sus valores: el log de un repositorio público lo puede leer cualquiera. Escribe
en `GITHUB_OUTPUT`:

- `changes`: recursos que cambian.
- `destroys`: cuántos se borran o se reemplazan (`delete`, `delete+create`, `create+delete`).
- `digest`: SHA-256 de la lista ordenada; el job de apply comprueba que su plan es el aprobado.

La clave de un `for_each` puede ser un correo (`app_impersonation["user:..."]` en GCP): se oculta en
el Markdown, pero la huella usa la dirección original. Si no, cambiar una persona por otra daría la
misma huella que el plan aprobado.

Solo biblioteca estándar: corre con el `python3` del runner, sin `uv sync`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from typing import Any

_SKIP = (["no-op"], ["read"])
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_DEFAULT_MODULE = "infra/terraform/aws"


def changed_resources(plan: dict[str, Any]) -> list[tuple[str, str]]:
    """(acción, dirección) de cada recurso que cambia, ordenado por dirección."""
    rows = [
        ("+".join(rc["change"]["actions"]), rc["address"])
        for rc in plan.get("resource_changes") or []
        if rc["change"]["actions"] not in _SKIP
    ]
    return sorted(rows, key=lambda row: (row[1], row[0]))


def summarize(
    rows: list[tuple[str, str]], title: str, module: str = _DEFAULT_MODULE
) -> tuple[dict[str, str], str]:
    """Salidas para GITHUB_OUTPUT y Markdown para GITHUB_STEP_SUMMARY."""
    destroys = sum(1 for action, _ in rows if "delete" in action.split("+"))
    canonical = "".join(f"{action}\t{address}\n" for action, address in rows)
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    outputs = {"changes": str(len(rows)), "destroys": str(destroys), "digest": digest}

    lines = [f"### terraform plan de `{module}` ({title})", ""]
    if not rows:
        lines.append("Sin cambios: la nube coincide con el código.")
    else:
        lines += ["| Acción | Recurso |", "|---|---|"]
        lines += [f"| {action} | `{_EMAIL.sub('<correo>', address)}` |" for action, address in rows]
        totals = f"Cambian {len(rows)} recursos; destroy o reemplazo: {destroys}"
        lines += ["", f"{totals}; huella `{digest[:12]}`."]
    return outputs, "\n".join(lines) + "\n\n"


def _append(path: str | None, text: str) -> None:
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)


def main() -> int:
    plan = json.load(sys.stdin)
    outputs, markdown = summarize(
        changed_resources(plan),
        os.environ.get("PLAN_TITLE", "plan"),
        os.environ.get("PLAN_MODULE", _DEFAULT_MODULE),
    )
    _append(os.environ.get("GITHUB_OUTPUT"), "".join(f"{k}={v}\n" for k, v in outputs.items()))
    _append(os.environ.get("GITHUB_STEP_SUMMARY"), markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
