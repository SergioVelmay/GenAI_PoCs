"""Fase 15.5: `deployed.tfvars` se publica en un repositorio público; no puede llevar datos."""

import re
from pathlib import Path

import pytest

GCP = Path(__file__).resolve().parents[2] / "infra" / "terraform" / "gcp"
DEPLOYED = (GCP / "deployed.tfvars").read_text(encoding="utf-8")

FORBIDDEN = {
    "correo": r"[\w.+-]+@(?!sha256:)[\w-]+\.[\w.-]+",
    "IP": r"\b(?:\d{1,3}\.){3}\d{1,3}\b",
    "ID del proyecto": r"genaipocs-dev-(?=[a-z]*\d)[a-z0-9]{6}\b",
    "número del proyecto": r"(?<![0-9a-f])\d{10,}(?![0-9a-f])",
    "cuenta de facturación": r"\b[0-9A-F]{6}-[0-9A-F]{6}-[0-9A-F]{6}\b",
    "URL": r"https?://|\.run\.app",
}
SAMPLES = {
    "correo": "user:ana@example.com",
    "IP": "203.0.113.7/32",
    "ID del proyecto": "genaipocs-dev-a1b2c3",
    "número del proyecto": "123456789012",
    "cuenta de facturación": "0A1B2C-3D4E5F-678901",
    "URL": "https://x.a.run.app",
}


@pytest.mark.parametrize("kind", FORBIDDEN)
def test_deployed_config_has_no_personal_data(kind: str) -> None:
    assert re.search(FORBIDDEN[kind], SAMPLES[kind])  # el patrón detecta lo que busca
    assert re.search(FORBIDDEN[kind], DEPLOYED) is None, f"deployed.tfvars contiene: {kind}"


def test_deployed_config_only_sets_declared_variables() -> None:
    names = re.findall(r"(?m)^(\w+)\s*=", DEPLOYED)
    declared = re.findall(
        r'(?m)^variable "(\w+)"', (GCP / "variables.tf").read_text(encoding="utf-8")
    )

    assert names and set(names) <= set(declared)
    personal = {"project_id", "billing_account", "budget_email", "developer_members"}
    assert not personal & set(names)
    # Lo efímero se enciende en local y con fecha de caducidad.
    assert "ephemeral_expires_on" not in names


def test_deployed_images_are_pinned_by_digest() -> None:
    images = re.findall(r'(?m)^\w+_image\s*=\s*"([^"]*)"', DEPLOYED)

    assert len(images) == 4
    assert all(
        re.fullmatch(r"ghcr\.io/sergiovelmay/genaipocs-[a-z-]+@sha256:[0-9a-f]{64}", image)
        for image in images
    )
