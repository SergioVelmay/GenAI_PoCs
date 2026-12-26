"""El zip de Cloud Run functions lleva justo lo que importa la función (fase 15.2).

Terraform empaqueta una lista fija de módulos (`sweeper_modules` en
`infra/terraform/gcp/sweeper.tf`). Con `*.py`, el adaptador de otra nube cambiaba la huella del
zip y obligaba a redesplegar sin cambio propio; con una lista, olvidar un módulo rompería la
función en la nube. Este test recorre los `import` de nivel de módulo desde `gcp/main.py` y exige
que la lista coincida.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]
PACKAGE_DIR = APP_DIR / "src" / "cloud_sweeper"
SWEEPER_TF = APP_DIR.parents[1] / "infra" / "terraform" / "gcp" / "sweeper.tf"
REQUIREMENTS = APP_DIR / "gcp" / "requirements.txt"


def _runtime_imports(path: Path) -> set[str]:
    """Módulos importados al cargar el fichero: sin los de funciones ni los de `TYPE_CHECKING`."""
    names: set[str] = set()

    def visit(nodes: list[ast.stmt]) -> None:
        for node in nodes:
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names.add(node.module)
            elif isinstance(node, ast.If):
                if "TYPE_CHECKING" not in ast.unparse(node.test):
                    visit(node.body)
                visit(node.orelse)
            elif isinstance(node, ast.Try):
                visit(node.body)

    visit(ast.parse(path.read_text(encoding="utf-8")).body)
    return names


def _closure() -> tuple[set[str], set[str]]:
    """Ficheros de `cloud_sweeper` que hacen falta y paquetes de terceros que importan."""
    files = {"__init__.py"}
    third_party: set[str] = set()
    pending = list(_runtime_imports(APP_DIR / "gcp" / "main.py"))
    # runner.cloud_ports importa `cloud_sweeper.<nube>` por nombre: en GCP, siempre gcp.
    pending.append("cloud_sweeper.gcp")
    while pending:
        name = pending.pop()
        top = name.split(".")[0]
        if top != "cloud_sweeper":
            if top not in sys.stdlib_module_names and top != "__future__":
                third_party.add(top)
            continue
        filename = name.split(".", 1)[1] + ".py"
        if filename in files:
            continue
        files.add(filename)
        pending.extend(_runtime_imports(PACKAGE_DIR / filename))
    return files, third_party


def _terraform_modules() -> set[str]:
    text = SWEEPER_TF.read_text(encoding="utf-8")
    match = re.search(r"sweeper_modules\s*=\s*\[(.*?)\]", text, re.S)
    assert match, "sweeper_modules no está en sweeper.tf"
    return set(re.findall(r'"([^"]+\.py)"', match.group(1)))


def test_zip_modules_are_exactly_what_the_function_imports() -> None:
    files, _ = _closure()
    assert _terraform_modules() == files


def test_zip_leaves_out_the_other_clouds() -> None:
    assert not _terraform_modules() & {"aws.py", "azure.py", "__main__.py"}


def test_third_party_imports_are_in_requirements() -> None:
    _, third_party = _closure()
    pinned = {
        line.split("==")[0].strip()
        for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }
    assert third_party <= pinned
