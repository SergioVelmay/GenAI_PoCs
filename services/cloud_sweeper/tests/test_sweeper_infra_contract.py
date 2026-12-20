"""Contrato entre el barrido y su infraestructura (`sweeper.tf`, `main.tf`), sin nube.

Los ajustes que lee la app y las etiquetas que decide la política tienen que salir de Terraform con
el mismo nombre: un error tipográfico solo se vería cuando el barrido no borrase nada.
"""

from __future__ import annotations

import re
from pathlib import Path

from cloud_sweeper.config import PREFIX
from cloud_sweeper.policy import EXPIRES_TAG, LAYER_TAG, Layer

APP_DIR = Path(__file__).resolve().parents[1]
TERRAFORM_DIR = APP_DIR.parents[1] / "infra" / "terraform" / "azure"
SWEEPER_TF = (TERRAFORM_DIR / "sweeper.tf").read_text(encoding="utf-8")
MAIN_TF = (TERRAFORM_DIR / "main.tf").read_text(encoding="utf-8")
CONFIG = (APP_DIR / "src" / "cloud_sweeper" / "config.py").read_text(encoding="utf-8")
FUNCTION_APP = (APP_DIR / "function_app.py").read_text(encoding="utf-8")


def _app_settings() -> set[str]:
    block = re.search(r"app_settings = merge\((.*?)\n  \)", SWEEPER_TF, re.DOTALL)
    assert block is not None
    return set(re.findall(r"^\s+([A-Za-z_]+)\s+=", block.group(1), re.MULTILINE))


def test_every_setting_the_app_reads_is_provisioned() -> None:
    read = {PREFIX + name for name in re.findall(r'get\("([A-Z_]+)"', CONFIG)}
    names = (
        "SUBSCRIPTION_ID",
        "RESOURCE_GROUP",
        "BUDGET_NAME",
        "KILL_RATIO",
        "APPLY",
        "CLIENT_ID",
        "APP_CONFIG_ENDPOINT",
        "APPLY_FLAG",
    )
    # CLOUD (checkpoint S→13) vale `azure` por defecto: el despliegue de Azure no la necesita.
    assert read == {PREFIX + n for n in (*names, "CLOUD")}
    schedule = re.findall(r'schedule="%([A-Z_]+)%"', FUNCTION_APP)
    assert (read - {PREFIX + "CLOUD"}) | set(schedule) <= _app_settings()


def test_the_tags_terraform_writes_are_the_ones_the_policy_reads() -> None:
    assert re.search(rf'^\s+{LAYER_TAG} = "{Layer.BASE}"', MAIN_TF, re.MULTILINE)
    assert f'{{ {LAYER_TAG} = "{Layer.EPHEMERAL}" }}' in MAIN_TF
    assert f"{{ {EXPIRES_TAG} = var.ephemeral_expires_on }}" in MAIN_TF


def test_function_apps_always_send_the_empty_storage_setting() -> None:
    # 14 A.9: con ignore_changes, azurerm 4.81 reescribía AzureWebJobsStorage con AccountKey en
    # cada actualización en sitio y el host fallaba con 403 (el Storage no admite claves).
    for name in ("sweeper.tf", "case_review.tf"):
        text = (TERRAFORM_DIR / name).read_text(encoding="utf-8")
        assert re.search(r'^\s+AzureWebJobsStorage\s+= ""$', text, re.MULTILINE)
        assert not re.search(r"ignore_changes\s*=\s*\[[^\]]*AzureWebJobsStorage", text)


def test_the_flag_and_the_reference_match_app_config() -> None:
    # 14 A.11: el nombre del flag y la clave de la referencia existen en App Configuration.
    app_config = (TERRAFORM_DIR / "app_config.tf").read_text(encoding="utf-8")
    assert re.search(r'^\s+sweeper_apply_flag\s+= "sweeper-apply"$', SWEEPER_TF, re.MULTILINE)
    assert 'get("APPLY_FLAG", "sweeper-apply")' in CONFIG
    assert "Key=SWEEPER:KILL_RATIO)" in SWEEPER_TF
    assert '"SWEEPER:KILL_RATIO" = tostring(var.sweeper_budget_kill_ratio)' in app_config
