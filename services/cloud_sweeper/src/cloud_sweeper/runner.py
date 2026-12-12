"""Una ejecución del barrido en la nube: configuración del entorno → adaptadores → informe.

Lo llama el disparador de la Function App (cada hora); se prueba sin host ni red inyectando la
credencial y el cliente HTTP.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime

import httpx
from azure.core.credentials import TokenCredential

from cloud_sweeper.azure import AppConfigFlags, ArmBudget, ArmInventory
from cloud_sweeper.config import SweeperConfig
from cloud_sweeper.ports import FeatureFlags
from cloud_sweeper.sweep import SweepReport, sweep

logger = logging.getLogger(__name__)


def managed_identity(config: SweeperConfig) -> TokenCredential:
    from azure.identity import ManagedIdentityCredential

    return ManagedIdentityCredential(client_id=config.client_id or None)


def resolve_apply(config: SweeperConfig, flags: FeatureFlags | None) -> tuple[bool, str]:
    """Modo borrado: el feature flag si existe y se puede leer; si no, el ajuste de la app. Un
    fallo de App Configuration no apaga la red de seguridad (sigue con lo que dijo Terraform)."""
    if flags is None:
        return config.apply, "env"
    try:
        flag = flags.is_enabled(config.apply_flag)
    except httpx.HTTPError as error:
        logger.warning("sweeper: no se pudo leer el flag %s (%s)", config.apply_flag, error)
        return config.apply, "env"
    if flag is None:
        return config.apply, "env"
    return flag, "flag"


def run_from_env(
    env: Mapping[str, str],
    *,
    credential_factory: Callable[[SweeperConfig], TokenCredential] = managed_identity,
    client: httpx.Client | None = None,
    flags_client: httpx.Client | None = None,
    now: datetime | None = None,
    wait: Callable[[], None] = lambda: time.sleep(60),
) -> SweepReport:
    config = SweeperConfig.from_env(env)
    credential = credential_factory(config)
    inventory = ArmInventory(
        subscription_id=config.subscription_id,
        resource_group=config.resource_group,
        credential=credential,
        client=client,
    )
    budget = ArmBudget(
        subscription_id=config.subscription_id,
        resource_group=config.resource_group,
        budget_name=config.budget_name,
        credential=credential,
        client=client,
    )
    flags = (
        AppConfigFlags(
            endpoint=config.app_config_endpoint, credential=credential, client=flags_client
        )
        if config.app_config_endpoint
        else None
    )
    apply, source = resolve_apply(config, flags)
    report = sweep(
        inventory,
        budget,
        now=now or datetime.now(UTC),
        kill_ratio=config.kill_ratio,
        apply=apply,
        wait=wait,
    )
    report.apply_source = source
    return report
