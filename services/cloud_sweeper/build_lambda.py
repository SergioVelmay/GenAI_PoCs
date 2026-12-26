"""Paquete zip de la Lambda del barrido de AWS (fase 13.3), desde el código de la rama.

    uv run python services/cloud_sweeper/build_lambda.py

Deja `services/cloud_sweeper/build/lambda.zip` (ignorado por Git), que es el que sube
`infra/terraform/aws/sweeper.tf`. Lleva `cloud_sweeper` y solo lo que necesita en AWS: `httpx`
(lo importa el runner) y `boto3`, con las versiones de `uv.lock` para no depender del boto3 que
traiga el runtime. Ni `azure-*` ni `genaipocs_core`. Las ruedas son de Linux arm64 (Graviton) y
Python 3.12, el runtime de la Lambda. El contenido es reproducible en Windows y en Linux: mismo
código y versiones, misma huella de contenido (`build/lambda.content.sha256`), que Terraform usa
para no volver a subir la Lambda si nada cambia. Por eso deja fuera lo que depende del equipo que
lo construye: `bin/` (lanzadores con la ruta del Python local) y los metadatos del instalador.
Solo usa la biblioteca estándar y `uv`: la CI lo ejecuta sin instalar el proyecto
(`.github/workflows/terraform-aws.yml`).
"""

from __future__ import annotations

import base64
import hashlib
import shutil
import subprocess
import tomllib
import zipfile
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
BUILD_DIR = APP_DIR / "build"
SITE_DIR = BUILD_DIR / "lambda"
ZIP_PATH = BUILD_DIR / "lambda.zip"
CONTENT_HASH_PATH = BUILD_DIR / "lambda.content.sha256"
LOCK_PATH = APP_DIR.parents[1] / "uv.lock"
PACKAGES = ("httpx", "boto3")
PLATFORM = "aarch64-manylinux_2_28"
PYTHON = "3.12"
FIXED_TIME = (2026, 1, 1, 0, 0, 0)  # fecha fija en el zip
# Los escribe el instalador y dependen de él y del equipo (huellas, lanzadores), no del paquete.
INSTALLER_FILES = {"RECORD", "INSTALLER", "REQUESTED", "direct_url.json"}
# Del paquete, fuera lo que no es de AWS: los adaptadores de las otras nubes y la CLI de Azure. La
# Lambda solo carga cloud_sweeper.aws (runner.cloud_ports), y así un cambio en el barrido de Azure
# o de GCP no cambia la huella del zip ni vuelve a subir la Lambda.
APP_EXCLUDED = ("azure*.py", "gcp*.py", "__main__.py")


def locked_versions() -> list[str]:
    """Las versiones de `uv.lock` de PACKAGES y de todas sus dependencias, las de los tests.

    Fijar solo los paquetes de arriba no basta: las dependencias transitivas se resolverían a la
    última versión el día de la construcción, y el zip de la CI no sería el del portátil.
    """
    lock = tomllib.loads(LOCK_PATH.read_text(encoding="utf-8"))
    by_name: dict[str, list[dict]] = {}
    for pkg in lock["package"]:
        by_name.setdefault(pkg["name"], []).append(pkg)
    pins: dict[str, str] = {}
    pending = list(PACKAGES)
    while pending:
        name = pending.pop()
        if name in pins:
            continue
        candidates = by_name[name]
        if len(candidates) != 1:
            raise SystemExit(f"{name} tiene {len(candidates)} versiones en uv.lock")
        pins[name] = candidates[0]["version"]
        pending.extend(dep["name"] for dep in candidates[0].get("dependencies", []))
    return [f"{name}=={version}" for name, version in sorted(pins.items())]


def packaged(path: Path) -> bool:
    """Si el fichero entra en el zip: fuera lo que cambia según el equipo que construye."""
    parts = path.relative_to(SITE_DIR).parts
    return not (
        parts[0] == "bin"
        or "__pycache__" in parts
        or (parts[0].endswith(".dist-info") and parts[-1] in INSTALLER_FILES)
    )


def install_dependencies() -> None:
    # Restricciones y no requisitos: uv evalúa los marcadores (sys_platform...) para Linux y deja
    # fuera lo que solo es de Windows.
    constraints = BUILD_DIR / "constraints.txt"
    constraints.write_text("\n".join(locked_versions()) + "\n", encoding="utf-8")
    subprocess.run(
        [
            "uv",
            "pip",
            "install",
            "--quiet",
            "--target",
            str(SITE_DIR),
            "--python-platform",
            PLATFORM,
            "--python-version",
            PYTHON,
            "--only-binary",
            ":all:",
            "--constraint",
            str(constraints),
            *PACKAGES,
        ],
        check=True,
    )


def copy_app() -> None:
    shutil.copytree(
        APP_DIR / "src" / "cloud_sweeper",
        SITE_DIR / "cloud_sweeper",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", *APP_EXCLUDED),
    )


def write_zip() -> str:
    """Escribe el zip y devuelve la huella de su contenido (base64 del SHA-256).

    La huella es de los nombres y los bytes de cada fichero, no del zip: los bytes comprimidos
    dependen de la zlib de quien construye (zlib-ng en el Python del portátil, zlib en la CI).
    Terraform la usa como `source_code_hash`, así que solo sube la Lambda si cambia el contenido.
    """
    # Orden por la ruta en texto: ordenar objetos Path no distingue mayúsculas en Windows y sí en
    # Linux, y el orden de las entradas cambia los bytes del zip.
    files = sorted(
        (p.relative_to(SITE_DIR).as_posix(), p)
        for p in SITE_DIR.rglob("*")
        if p.is_file() and packaged(p)
    )
    content = hashlib.sha256()
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, path in files:
            info = zipfile.ZipInfo(name, FIXED_TIME)
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            data = path.read_bytes()
            archive.writestr(info, data)
            content.update(f"{name}\0{hashlib.sha256(data).hexdigest()}\n".encode())
    return base64.b64encode(content.digest()).decode()


def main() -> int:
    shutil.rmtree(SITE_DIR, ignore_errors=True)
    SITE_DIR.mkdir(parents=True)
    install_dependencies()
    copy_app()
    digest = write_zip()
    CONTENT_HASH_PATH.write_text(digest + "\n", encoding="utf-8")
    size_mb = ZIP_PATH.stat().st_size / 1_000_000
    where = ZIP_PATH.relative_to(APP_DIR.parents[1]).as_posix()
    print(f"{where}: {size_mb:.1f} MB, contenido {digest}")
    # Para comparar con la CI si las huellas no coinciden: qué versiones han entrado.
    print(" ".join(sorted(p.name.removesuffix(".dist-info") for p in SITE_DIR.glob("*.dist-info"))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
