"""Paquetes zip de las Function Apps de Azure (fase 14 B.6), desde el código de la rama.

    uv run --no-project python scripts/build_azure_functions.py            # las dos
    uv run --no-project python scripts/build_azure_functions.py sweeper    # solo el barrido
    uv run --no-project python scripts/build_azure_functions.py --smoke    # y cargar la app (Linux)

Deja `build/azure-functions/<app>.zip` (ignorado por Git) y la huella de su contenido en
`<app>.content.sha256`. Se despliega aparte, con Entra ID y sin compilación remota:

    az functionapp deployment source config-zip -g <rg> -n <app> \
      --src build/azure-functions/<app>.zip --build-remote false

Hasta la 14 B el paquete se montaba a mano en `.tmp/` (14 A.7, 14 A.9 y 14 B.2), con
`pip install` sin versiones fijadas y el paquete del barrido entero, con los adaptadores de AWS y
GCP. Ahora:

- **Solo lo que importa la app.** Se recorren los `import` desde `function_app.py` (también los de
  dentro de funciones: el barrido importa `azure.identity` al ejecutarse) más los que se cargan
  por nombre (`cloud_sweeper.azure`, desde `runner.cloud_ports`). `aws.py`, `gcp.py`,
  `gcp_http.py` y `__main__.py` se quedan fuera, y un cambio en ellos no cambia la huella.
- **Las versiones de `uv.lock`**, también las transitivas, para Linux x86_64 (Flex Consumption) y
  Python 3.12: el zip de la CI es el del portátil.
- **Reproducible**: fecha fija y orden por ruta en texto. La huella es la de los nombres y los bytes
  de cada fichero, no la del zip (la zlib de quien construye cambia los bytes comprimidos).

Disposición que espera el host de Python: `function_app.py` y `host.json` en la raíz, el código
de la app al lado y las dependencias en `.python_packages/lib/site-packages`. Solo usa la
biblioteca estándar y `uv`: la CI lo ejecuta sin instalar el proyecto
(`.github/workflows/functions-azure.yml`).
"""

from __future__ import annotations

import argparse
import ast
import base64
import hashlib
import shutil
import subprocess
import sys
import tomllib
import zipfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = ROOT / "build" / "azure-functions"
LOCK_PATH = ROOT / "uv.lock"
SITE_PACKAGES = Path(".python_packages") / "lib" / "site-packages"
PLATFORM = "x86_64-manylinux_2_28"
PYTHON = "3.12"
FIXED_TIME = (2026, 1, 1, 0, 0, 0)
# Los escribe el instalador y dependen de él y del equipo (huellas, lanzadores), no del paquete.
INSTALLER_FILES = {"RECORD", "INSTALLER", "REQUESTED", "direct_url.json"}
# Módulo de terceros importado → distribución que lo trae (el prefijo más largo manda).
DISTRIBUTIONS = {
    "httpx": "httpx",
    "azure.core": "azure-core",
    "azure.identity": "azure-identity",
    "azure.functions": "azure-functions",
    "azure.durable_functions": "azure-functions-durable",
}


@dataclass(frozen=True)
class FunctionAppPackage:
    name: str
    app_dir: Path
    package: str  # paquete propio, en src/<package>
    packages: tuple[str, ...]  # distribuciones de PyPI (con sus dependencias de uv.lock)
    functions: tuple[str, ...]  # las que debe registrar function_app.py (comprobación --smoke)
    loaded_by_name: tuple[str, ...] = ()  # importlib.import_module("...") que el AST no ve

    @property
    def source(self) -> Path:
        return self.app_dir / "src" / self.package


APPS = {
    "sweeper": FunctionAppPackage(
        name="sweeper",
        app_dir=ROOT / "services" / "cloud_sweeper",
        package="cloud_sweeper",
        packages=("azure-functions", "azure-identity", "httpx"),
        functions=("sweep",),
        loaded_by_name=("cloud_sweeper.azure",),
    ),
    "review": FunctionAppPackage(
        name="review",
        app_dir=ROOT / "services" / "review_functions",
        package="review_functions",
        packages=("azure-functions", "azure-functions-durable"),
        functions=(
            "case_review",
            "decide",
            "notify_reviewers",
            "publish_review",
            "start_case_review",
        ),
    ),
}


def imports_of(path: Path) -> set[str]:
    """Todos los módulos que importa el fichero, también dentro de funciones, sin los relativos."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
    return names


def closure(app: FunctionAppPackage) -> tuple[set[str], set[str]]:
    """Ficheros del paquete propio que hacen falta y módulos de terceros que se importan."""
    files = {"__init__.py"}
    third_party: set[str] = set()
    pending = [*imports_of(app.app_dir / "function_app.py"), *app.loaded_by_name]
    while pending:
        name = pending.pop()
        top = name.split(".")[0]
        if top != app.package:
            if top not in sys.stdlib_module_names and top != "__future__":
                third_party.add(name)
            continue
        if "." not in name:
            continue
        filename = name.split(".", 1)[1].replace(".", "/") + ".py"
        if filename in files:
            continue
        files.add(filename)
        pending.extend(imports_of(app.source / filename))
    return files, third_party


def distribution_of(module: str) -> str | None:
    """La distribución de PyPI que trae el módulo, por el prefijo más largo de DISTRIBUTIONS."""
    parts = module.split(".")
    for size in range(len(parts), 0, -1):
        dist = DISTRIBUTIONS.get(".".join(parts[:size]))
        if dist:
            return dist
    return None


def locked_versions(packages: tuple[str, ...]) -> dict[str, str]:
    """Las versiones de `uv.lock` de los paquetes y de todas sus dependencias."""
    lock = tomllib.loads(LOCK_PATH.read_text(encoding="utf-8"))
    by_name: dict[str, list[dict[str, object]]] = {}
    for pkg in lock["package"]:
        by_name.setdefault(pkg["name"], []).append(pkg)
    pins: dict[str, str] = {}
    pending = list(packages)
    while pending:
        name = pending.pop()
        if name in pins:
            continue
        candidates = by_name[name]
        if len(candidates) != 1:
            raise SystemExit(f"{name} tiene {len(candidates)} versiones en uv.lock")
        pins[name] = str(candidates[0]["version"])
        deps = candidates[0].get("dependencies", [])
        assert isinstance(deps, list)
        pending.extend(dep["name"] for dep in deps)
    return dict(sorted(pins.items()))


def install_dependencies(app: FunctionAppPackage, site: Path) -> None:
    # Restricciones y no requisitos: uv evalúa los marcadores (sys_platform...) para Linux y deja
    # fuera lo que solo es de Windows.
    constraints = BUILD_DIR / f"{app.name}.constraints.txt"
    pins = locked_versions(app.packages)
    constraints.write_text("".join(f"{n}=={v}\n" for n, v in pins.items()), encoding="utf-8")
    subprocess.run(
        [
            "uv",
            "pip",
            "install",
            "--quiet",
            "--target",
            str(site),
            "--python-platform",
            PLATFORM,
            "--python-version",
            PYTHON,
            "--only-binary",
            ":all:",
            "--constraint",
            str(constraints),
            *app.packages,
        ],
        check=True,
    )


def packaged(relative: Path) -> bool:
    """Si el fichero entra en el zip: fuera lo que cambia según el equipo que construye."""
    parts = relative.parts
    if "__pycache__" in parts or relative.suffix == ".pyc":
        return False
    if parts[: len(SITE_PACKAGES.parts)] == SITE_PACKAGES.parts:
        rest = parts[len(SITE_PACKAGES.parts) :]
        return not (
            rest[0] == "bin" or (rest[0].endswith(".dist-info") and rest[-1] in INSTALLER_FILES)
        )
    return True


def stage(app: FunctionAppPackage, staging: Path) -> None:
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    for entry in ("function_app.py", "host.json"):
        shutil.copy2(app.app_dir / entry, staging / entry)
    files, _ = closure(app)
    for filename in sorted(files):
        target = staging / app.package / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(app.source / filename, target)
    install_dependencies(app, staging / SITE_PACKAGES)


def write_zip(staging: Path, zip_path: Path) -> str:
    """Escribe el zip y devuelve la huella de su contenido (base64 del SHA-256)."""
    files = sorted(
        (p.relative_to(staging).as_posix(), p)
        for p in staging.rglob("*")
        if p.is_file() and packaged(p.relative_to(staging))
    )
    content = hashlib.sha256()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, path in files:
            info = zipfile.ZipInfo(name, FIXED_TIME)
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            data = path.read_bytes()
            archive.writestr(info, data)
            content.update(f"{name}\0{hashlib.sha256(data).hexdigest()}\n".encode())
    return base64.b64encode(content.digest()).decode()


def build(app: FunctionAppPackage) -> Path:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    staging = BUILD_DIR / app.name
    stage(app, staging)
    zip_path = BUILD_DIR / f"{app.name}.zip"
    digest = write_zip(staging, zip_path)
    (BUILD_DIR / f"{app.name}.content.sha256").write_text(digest + "\n", encoding="utf-8")
    size_mb = zip_path.stat().st_size / 1_000_000
    own = sorted(closure(app)[0])
    print(f"{zip_path.relative_to(ROOT).as_posix()}: {size_mb:.1f} MB, contenido {digest}")
    print(f"  {app.package}: {' '.join(own)}")
    deps = sorted(
        p.name.removesuffix(".dist-info") for p in (staging / SITE_PACKAGES).glob("*.dist-info")
    )
    print(f"  dependencias: {' '.join(deps)}")
    return zip_path


# Carga function_app.py como el host: solo con lo que trae el zip (-I deja fuera el entorno de
# quien construye) y lista las funciones registradas. En la 14 A, cuatro despliegues seguidos
# quedaron con 0 funciones y solo se vio en App Insights.
SMOKE = """
import sys
root = sys.argv[1]
sys.path[:0] = [root, root + "/.python_packages/lib/site-packages"]
import function_app
print(" ".join(sorted(f.get_function_name() for f in function_app.app.get_functions())))
"""


def smoke(app: FunctionAppPackage) -> None:
    """Importa la app desde el paquete y compara sus funciones con las esperadas."""
    if not sys.platform.startswith("linux"):
        print(f"  {app.name}: --smoke solo en Linux (las ruedas son de Linux x86_64); se omite")
        return
    staging = BUILD_DIR / app.name
    command = ["uv", "run", "--no-project", "--python", PYTHON, "python", "-I", "-c", SMOKE]
    found = subprocess.run(
        [*command, str(staging)], check=True, capture_output=True, text=True
    ).stdout.split()
    if sorted(found) != sorted(app.functions):
        raise SystemExit(f"{app.name}: funciones {found}, se esperaban {sorted(app.functions)}")
    print(f"  {app.name}: {len(found)} funciones registradas ({' '.join(found)})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "apps", nargs="*", metavar="app", help=f"{', '.join(APPS)} (por defecto, todas)"
    )
    parser.add_argument("--smoke", action="store_true", help="cargar cada app desde su paquete")
    args = parser.parse_args(argv)
    unknown = sorted(set(args.apps) - set(APPS))
    if unknown:
        parser.error(f"apps desconocidas: {', '.join(unknown)}")
    for name in args.apps or list(APPS):
        build(APPS[name])
        if args.smoke:
            smoke(APPS[name])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
