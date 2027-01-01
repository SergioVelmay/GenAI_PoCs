"""Fase 15.5: quita datos del proyecto de la salida de Terraform en la CI de un repo público.

    grep ... plan.log | python3 ci/redact.py   (en infra/terraform/gcp)

Lo llama `.github/workflows/terraform-gcp.yml` con los errores del plan y del apply. GitHub ya
enmascara los secretos, pero solo su texto exacto: el número del proyecto, las URL de Cloud Run o
una IP no son secretos guardados y saldrían tal cual. `GCP_PROJECT_ID` (entorno) se oculta también
dentro de otros nombres, como el de una cuenta de servicio.

Solo biblioteca estándar: corre con el `python3` del runner, sin `uv sync`.
"""

from __future__ import annotations

import os
import re
import sys

_PATTERNS = (
    (re.compile(r"https?://[\w.-]+\.(?:run\.app|cloudfunctions\.net)[^\s\"']*"), "<url>"),
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "<correo>"),
    (re.compile(r"\b[0-9A-F]{6}-[0-9A-F]{6}-[0-9A-F]{6}\b"), "<facturación>"),
    (re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.]*\d)"), "<ip>"),
    (re.compile(r"(?<![0-9A-Za-z:])(?:[0-9A-Fa-f]{0,4}:){3,7}[0-9A-Fa-f]{0,4}"), "<ip>"),
    (re.compile(r"(?<![0-9A-Za-z])\d{10,}(?![0-9A-Za-z])"), "<número>"),
)


def redact(text: str, project_id: str = "") -> str:
    # El proyecto, antes que los números: su ID puede contenerlos.
    if project_id:
        text = text.replace(project_id, "<proyecto>")
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def main() -> int:
    project_id = os.environ.get("GCP_PROJECT_ID", "")
    for line in sys.stdin:
        sys.stdout.write(redact(line, project_id))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
