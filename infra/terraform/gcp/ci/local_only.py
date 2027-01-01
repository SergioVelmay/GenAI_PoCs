"""Fase 15.5: para el apply de la CI si el plan toca identidades o permisos del proyecto.

    terraform show -json tfplan | python3 ci/local_only.py   (en infra/terraform/gcp)

La cuenta de apply de la CI no puede crear cuentas de servicio, roles propios ni conceder roles en
el proyecto: con esos permisos podría darse cualquier otro, y las condiciones de IAM no permiten
excluir cuentas concretas (documentación de Google, leída el 01-01-2027). Esos cambios los aplica
una persona desde su equipo. Sin esta comprobación, el apply fallaría a medias con un 403.

Solo biblioteca estándar: corre con el `python3` del runner, sin `uv sync`.
"""

from __future__ import annotations

import json
import sys
from typing import Any

_PREFIXES = (
    "google_billing_account_iam_",
    "google_iam_",
    "google_project_iam_",
    "google_service_account",
)
_SKIP = (["no-op"], ["read"])


def local_only(plan: dict[str, Any]) -> list[str]:
    """Tipo y nombre (sin la clave del `for_each`, que puede ser un correo) de lo que no aplica."""
    return sorted(
        {
            f"{rc['type']}.{rc['name']}"
            for rc in plan.get("resource_changes") or []
            if rc["type"].startswith(_PREFIXES) and rc["change"]["actions"] not in _SKIP
        }
    )


def main() -> int:
    blocked = local_only(json.load(sys.stdin))
    for address in blocked:
        print(f"::error::{address}: identidad o permiso del proyecto, se aplica en local.")
    return 1 if blocked else 0


if __name__ == "__main__":
    raise SystemExit(main())
