"""Comprueba que cada fila de las tablas de seguridad apunta a algo que existe (fase S.1).

    uv run python scripts/check_threat_model.py [doc.md ...]

Sin argumentos revisa `docs/fase-s-seguridad.md`. En cada fila de tabla (línea que empieza por
`|`) busca dos tipos de referencia:

- Rutas del repo entre comillas invertidas, relativas a la raíz: `packages/harness/src/x.py`,
  `services/review_functions/` o `uv.lock`. Con `::nombre` además comprueba que el fichero define
  esa función o clase (`ruta/test_x.py::test_algo`), que es como se cita un test.
- Enlaces Markdown relativos al doc: `[informe](../evals/reports/attacks.md#ancla)` (sin el ancla).

Sale con código 1 si alguna no existe. Las rutas con comodines (`*`, `{a,b}`) o números de línea
(`x.py:12`) también fallan: no se pueden comprobar, y los números de línea caducan con cualquier
cambio. Así, el modelo de amenazas no puede citar un test que se borró o se renombró.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DOCS = (Path("docs/fase-s-seguridad.md"),)

FILE_SUFFIXES = (".py", ".md", ".json", ".jsonl", ".yml", ".yaml", ".tf", ".toml", ".lock", ".hcl")
CODE_SPAN = re.compile(r"`([^`]+)`")
MD_LINK = re.compile(r"\]\(([^)\s]+)\)")
PATH_TOKEN = re.compile(r"^[A-Za-z0-9_.\-/]+(?:::[A-Za-z_][A-Za-z0-9_]*)?$")


@dataclass(frozen=True)
class Problem:
    line: int
    reference: str
    reason: str


def _looks_like_path(token: str) -> bool:
    """Lo que parece una ruta del repo: tiene `/` o termina en una extensión conocida.

    Lo que empieza por `/` es una ruta HTTP (`/ask`, `/cases`), no un fichero: las del repo son
    relativas a la raíz.
    """
    if "://" in token or " " in token or token.startswith("/"):
        return False
    base = token.split("::", 1)[0]
    return "/" in base or base.endswith(FILE_SUFFIXES)


def _defines(path: Path, name: str) -> bool:
    pattern = re.compile(rf"^\s*(?:async\s+def|def|class)\s+{re.escape(name)}\b", re.MULTILINE)
    return bool(pattern.search(path.read_text(encoding="utf-8")))


def _check_code_span(token: str, root: Path) -> str | None:
    if not PATH_TOKEN.match(token):
        return "no es una ruta comprobable (sin comodines ni números de línea)"
    path_part, _, name = token.partition("::")
    path = root / path_part
    if not path.exists():
        return "no existe"
    if name:
        if not path.is_file():
            return "no es un fichero"
        if not _defines(path, name):
            return f"no define `{name}`"
    return None


def _check_link(target: str, doc: Path) -> str | None:
    if target.startswith(("http://", "https://", "mailto:", "#")):
        return None
    relative = target.split("#", 1)[0]
    if not (doc.parent / relative).exists():
        return "no existe (enlace relativo al doc)"
    return None


def check(doc: Path, root: Path = ROOT) -> tuple[list[Problem], int]:
    """Devuelve los problemas del doc y cuántas referencias ha comprobado."""
    problems: list[Problem] = []
    checked = 0
    for number, line in enumerate(doc.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.lstrip().startswith("|"):
            continue
        for token in CODE_SPAN.findall(line):
            if not _looks_like_path(token):
                continue
            checked += 1
            if reason := _check_code_span(token, root):
                problems.append(Problem(number, token, reason))
        for target in MD_LINK.findall(line):
            checked += 1
            if reason := _check_link(target, doc):
                problems.append(Problem(number, target, reason))
    return problems, checked


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "docs", nargs="*", type=Path, help="Docs que revisar (por defecto, el de la fase S)"
    )
    args = parser.parse_args(argv)
    docs = [doc if doc.is_absolute() else ROOT / doc for doc in (args.docs or DEFAULT_DOCS)]
    broken = 0
    for doc in docs:
        problems, checked = check(doc)
        broken += len(problems)
        print(f"{_display(doc)}: {checked} referencias comprobadas, {len(problems)} rotas")
        for problem in problems:
            print(f"  línea {problem.line}: `{problem.reference}` {problem.reason}")
    return 1 if broken else 0


def _display(doc: Path) -> str:
    try:
        return doc.relative_to(ROOT).as_posix()
    except ValueError:
        return doc.as_posix()


if __name__ == "__main__":
    sys.exit(main())
