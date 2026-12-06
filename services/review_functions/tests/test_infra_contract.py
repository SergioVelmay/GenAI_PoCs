"""Contrato entre la app de la 9.P2 y su infraestructura de la 9.P3 (`case_review.tf`), sin nube.

Lo que la app lee del entorno (conexiones, task hub, plazo) y las colas de sus enlaces tienen que
existir en Terraform con el mismo nombre: un error tipográfico solo se vería al desplegar.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from review_functions.orchestration import CASE_OUTCOMES, CASE_REVIEW_REQUESTS, CASE_REVIEWS

APP_DIR = Path(__file__).resolve().parents[1]
REPO = APP_DIR.parents[1]
TERRAFORM = (REPO / "infra" / "terraform" / "azure" / "case_review.tf").read_text(encoding="utf-8")
FUNCTION_APP = (APP_DIR / "function_app.py").read_text(encoding="utf-8")


def _app_settings() -> set[str]:
    block = re.search(r"app_settings = merge\((.*?)\n  \)", TERRAFORM, re.DOTALL)
    assert block is not None
    return set(re.findall(r"^\s+([A-Za-z_]+)\s+=", block.group(1), re.MULTILINE))


def test_every_setting_the_app_reads_is_provisioned() -> None:
    settings = _app_settings()
    read_by_app = set(re.findall(r'os\.environ\["([A-Z_]+)"\]', FUNCTION_APP))
    assert read_by_app == {"REVIEW_SLA_SECONDS"}
    assert read_by_app <= settings

    # Conexión de los enlaces con identidad (<prefijo>__...).
    [connection] = re.findall(r'^SERVICEBUS = \(?\s*"([A-Za-z]+)"', FUNCTION_APP, re.MULTILINE)
    for suffix in ("fullyQualifiedNamespace", "credential", "clientId"):
        assert f"{connection}__{suffix}" in settings
    # El host (y Durable sobre Azure Storage) usa AzureWebJobsStorage, también con identidad.
    for suffix in ("accountName", "credential", "clientId"):
        assert f"AzureWebJobsStorage__{suffix}" in settings

    # host.json toma el task hub de un ajuste (%NOMBRE%).
    host = json.loads((APP_DIR / "host.json").read_text(encoding="utf-8"))
    hub = host["extensions"]["durableTask"]["hubName"]
    assert hub.startswith("%") and hub.endswith("%") and hub.strip("%") in settings


def test_the_queues_of_the_bindings_are_provisioned() -> None:
    queues = set(re.findall(r'=\s+"(case\.[a-z_]+)"', TERRAFORM))
    assert {CASE_OUTCOMES, CASE_REVIEW_REQUESTS, CASE_REVIEWS} == queues


def test_the_runtime_matches_the_package() -> None:
    project = tomllib.loads((APP_DIR / "pyproject.toml").read_text(encoding="utf-8"))
    [runtime] = re.findall(r'runtime_version\s+=\s+"([0-9.]+)"', TERRAFORM)
    assert project["project"]["requires-python"] == f">={runtime}"
