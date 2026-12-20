"""Paquete zip de la Lambda del barrido de AWS (fase 13.3), desde el código de la rama.

    uv run python services/cloud_sweeper/build_lambda.py

Deja `services/cloud_sweeper/build/lambda.zip` (ignorado por Git), que es el que sube
`infra/terraform/aws/sweeper.tf`. Lleva `cloud_sweeper` y solo lo que necesita en AWS: `httpx`
(lo importa el runner) y `boto3`, con las versiones de `uv.lock` para no depender del boto3 que
traiga el runtime. Ni `azure-*` ni `genaipocs_core`. Las ruedas son de Linux arm64 (Graviton) y
Python 3.12, el runtime de la Lambda. El zip es reproducible: mismo código y versiones, misma
huella, y Terraform no lo vuelve a subir si nada cambia.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import shutil
import subprocess
import zipfile
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
BUILD_DIR = APP_DIR / "build"
SITE_DIR = BUILD_DIR / "lambda"
ZIP_PATH = BUILD_DIR / "lambda.zip"
PACKAGES = ("httpx", "boto3", "botocore")
PLATFORM = "aarch64-manylinux_2_28"
PYTHON = "3.12"
FIXED_TIME = (2026, 1, 1, 0, 0, 0)  # fecha fija en el zip: misma entrada, mismos bytes


def install_dependencies() -> None:
    pins = [f"{name}=={importlib.metadata.version(name)}" for name in PACKAGES]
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
            *pins,
        ],
        check=True,
    )


def copy_app() -> None:
    shutil.copytree(
        APP_DIR / "src" / "cloud_sweeper",
        SITE_DIR / "cloud_sweeper",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )


def write_zip() -> str:
    files = sorted(p for p in SITE_DIR.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            info = zipfile.ZipInfo(path.relative_to(SITE_DIR).as_posix(), FIXED_TIME)
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, path.read_bytes())
    return hashlib.sha256(ZIP_PATH.read_bytes()).hexdigest()


def main() -> int:
    shutil.rmtree(SITE_DIR, ignore_errors=True)
    SITE_DIR.mkdir(parents=True)
    install_dependencies()
    copy_app()
    digest = write_zip()
    size_mb = ZIP_PATH.stat().st_size / 1_000_000
    print(f"{ZIP_PATH.relative_to(APP_DIR.parents[1])}: {size_mb:.1f} MB, sha256 {digest[:12]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
