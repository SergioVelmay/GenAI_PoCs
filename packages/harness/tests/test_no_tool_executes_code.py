"""ASI05 (ejecución de código inesperada): ninguna tool ejecuta código (S.6).

El agente solo actúa a través de tools, así que si ninguna evalúa código, lanza procesos ni carga
módulos por nombre, un prompt injection no puede convertirse en ejecución remota. El test recorre
con `ast` todos los módulos que definen tools (`Tool(...)` del registro o `@<servidor>.tool`) y
falla si aparece una de esas construcciones. Un módulo de tools nuevo entra solo.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SOURCES = [*ROOT.glob("packages/*/src"), *ROOT.glob("services/*/src")]

FORBIDDEN_CALLS = frozenset({"eval", "exec", "compile", "__import__", "breakpoint"})
FORBIDDEN_MODULES = frozenset({"subprocess", "importlib", "runpy", "pty", "code", "pickle"})
FORBIDDEN_ATTRIBUTES = frozenset(
    {
        "system",
        "popen",
        "execv",
        "execve",
        "execvp",
        "spawnv",
        "spawnl",
        "startfile",
        "create_subprocess_exec",
        "create_subprocess_shell",
        "import_module",
    }
)


def _defines_tools(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == "Tool":
                return True
            if isinstance(func, ast.Attribute) and func.attr == "tool":  # @servidor.tool(...)
                return True
    return False


def _tool_modules() -> dict[Path, ast.Module]:
    modules = {}
    for source in SOURCES:
        for path in source.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            if _defines_tools(tree):
                modules[path] = tree
    return modules


def _violations(tree: ast.Module) -> list[str]:
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.split(".")[0] in FORBIDDEN_MODULES]
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".")[0] in FORBIDDEN_MODULES:
                found.append(node.module)
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in FORBIDDEN_CALLS:
                found.append(f"{func.id}()")
            elif isinstance(func, ast.Attribute) and func.attr in FORBIDDEN_ATTRIBUTES:
                found.append(f".{func.attr}()")
    return found


def test_the_scan_finds_every_tool_module() -> None:
    # Sin esto, el test pasaría en vacío si cambiara la forma de declarar las tools.
    names = {path.name for path in _tool_modules()}
    assert {"ticketing.py", "knowledge.py", "skills.py", "memory_tools.py"} <= names
    assert {"case_reply.py", "partner_email.py", "third_party.py"} <= names


def test_no_tool_module_executes_code() -> None:
    offenders = {
        str(path.relative_to(ROOT)): found
        for path, tree in _tool_modules().items()
        if (found := _violations(tree))
    }
    assert offenders == {}


def test_the_scan_would_catch_code_execution() -> None:
    tree = ast.parse(
        "import subprocess\nfrom importlib import import_module\n"
        "async def handler(args, ctx):\n    eval(args.code)\n    os.system(args.cmd)\n"
        "    re.compile('x')\n"
    )
    assert _violations(tree) == ["subprocess", "importlib", "eval()", ".system()"]
