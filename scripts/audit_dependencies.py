"""Gate de vulnerabilidades conocidas en `uv.lock` (fase S.6; LLM04 y ASI04 del modelo de amenazas).

Ejecuta `uv audit --locked` (base de datos OSV) y falla si aparece una vulnerabilidad que la
política de abajo no acepta. Hay dos formas de aceptarla, y cada una lleva su porqué:

- `UNTIL_FIXED`: aceptada solo mientras no exista versión con el arreglo. El día que salga, el
  gate falla y hay que subirla (o razonar por qué no).
- `ACCEPTED`: aceptada aunque haya arreglo, porque subirla arrastra un cambio mayor que el riesgo.

Uso:
    uv run python scripts/audit_dependencies.py            # = CI
    uv run python scripts/audit_dependencies.py --json fichero.json   # sin red, desde un informe
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

UNTIL_FIXED: dict[str, str] = {
    "orjson": "Lo usa LangGraph (checkpoints de PostgreSQL). Sin versión arreglada a 17-12-2026.",
    "diskcache": "Caché de ragas (evals). Deserializa con pickle solo su propio directorio.",
    "ragas": "SSRF en el módulo multimodal, que las evals no usan.",
    "pillow": (
        "ImageMath (división entera que provoca una excepción de hardware), que el repo no usa: "
        "llega por llama-index, matplotlib, PyRIT, ragas y reportlab. Sin versión arreglada a "
        "26-12-2026."
    ),
}
ACCEPTED: dict[str, str] = {
    "filelock": (
        "Ataques locales sobre el directorio del cerrojo (datasets, huggingface-hub, litellm, "
        "tldextract). Subir a 4.x arrastra boto3, litellm y una bifurcación de pydantic en el "
        "lock. Dependabot para uv lo propondrá."
    ),
    "transformers": (
        "Solo con el extra redteam (PyRIT). El fallo está en `transformers serve`, que no se usa. "
        "Subir a >=5.18 exige huggingface-hub>=1.31 y click>=8.4.2, y deepeval (extra evals) fija "
        "click<8.4: los dos extras dejarían de caber en el mismo lock (26-12-2026)."
    ),
}


@dataclass(frozen=True, slots=True)
class Finding:
    package: str
    version: str
    id: str
    fixed: bool
    summary: str


def findings(report: dict[str, Any]) -> list[Finding]:
    return [
        Finding(
            package=v["dependency"]["name"],
            version=v["dependency"]["version"],
            id=v["id"],
            fixed=bool(v.get("fix_versions")),
            summary=v.get("summary", ""),
        )
        for v in report.get("vulnerabilities", [])
    ]


def blocking(items: list[Finding]) -> list[Finding]:
    """Las que la política no acepta: paquete desconocido, o `UNTIL_FIXED` ya con arreglo."""
    return [
        f
        for f in items
        if f.package not in ACCEPTED and not (f.package in UNTIL_FIXED and not f.fixed)
    ]


def _audit() -> dict[str, Any]:
    result = subprocess.run(
        ["uv", "audit", "--locked", "--output-format", "json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    return dict(json.loads(result.stdout))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", type=Path, help="Informe de `uv audit --output-format json`")
    args = parser.parse_args()
    report = json.loads(args.json.read_text("utf-8")) if args.json else _audit()
    items = findings(report)
    per_package = Counter((f.package, f.version) for f in items)
    print(f"Paquetes auditados: {report.get('summary', {}).get('audited_packages', '?')}")
    for (package, version), count in sorted(per_package.items()):
        reason = UNTIL_FIXED.get(package) or ACCEPTED.get(package) or "SIN ACEPTAR"
        print(f"  {package} {version}: {count} · {reason}")
    for status in report.get("adverse_statuses", []):
        print(f"  Aviso: {status['name']} está {status['status']}")
    failing = blocking(items)
    for f in failing:
        print(f"BLOQUEA {f.package} {f.version} {f.id}: {f.summary}", file=sys.stderr)
    print(f"{len(items)} vulnerabilidades conocidas, {len(failing)} sin aceptar")
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
