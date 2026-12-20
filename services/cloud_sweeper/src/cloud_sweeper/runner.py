"""Una ejecución del barrido en la nube: configuración del entorno → adaptadores → informe.

Lo llama el disparador de la Function App (cada hora); se prueba sin host ni red inyectando la
credencial y el cliente HTTP.

Multinube (checkpoint S→13): con `SWEEPER__CLOUD` distinto de `azure`, los puertos los construye
`cloud_sweeper.<nube>.build_ports(config)`. Cada fase añade su módulo (`aws.py`, `gcp.py`) sin
tocar este. Un disparador por eventos (el aviso del presupuesto por Pub/Sub o SNS) pasa el gasto
ya calculado en `budget`, en lugar de que el adaptador lo consulte.
"""

from __future__ import annotations

import importlib
import logging
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, cast

import httpx

from cloud_sweeper.config import SweeperConfig
from cloud_sweeper.ports import BudgetReader, FeatureFlags, SweepPorts
from cloud_sweeper.sweep import SweepReport, sweep

if TYPE_CHECKING:
    # Solo Azure la necesita: el paquete de otra nube no tiene por qué cargar azure-core.
    from azure.core.credentials import TokenCredential

logger = logging.getLogger(__name__)


def managed_identity(config: SweeperConfig) -> TokenCredential:
    from azure.identity import ManagedIdentityCredential

    return ManagedIdentityCredential(client_id=config.client_id or None)


def cloud_ports(config: SweeperConfig) -> SweepPorts:
    """Puertos de una nube distinta de Azure: `cloud_sweeper.<nube>.build_ports(config)`."""
    try:
        module = importlib.import_module(f"cloud_sweeper.{config.cloud}")
    except ModuleNotFoundError as error:
        raise NotImplementedError(f"sweeper: sin adaptador para {config.cloud}") from error
    build = getattr(module, "build_ports", None)
    if build is None:
        raise NotImplementedError(f"sweeper: cloud_sweeper.{config.cloud} sin build_ports")
    return cast("Callable[[SweeperConfig], SweepPorts]", build)(config)


def azure_ports(
    config: SweeperConfig,
    credential_factory: Callable[[SweeperConfig], TokenCredential],
    client: httpx.Client | None,
    flags_client: httpx.Client | None,
) -> SweepPorts:
    from cloud_sweeper.azure import AppConfigFlags, ArmBudget, ArmInventory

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
    return SweepPorts(inventory, budget, flags)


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
    budget: BudgetReader | None = None,
) -> SweepReport:
    config = SweeperConfig.from_env(env)
    ports = (
        azure_ports(config, credential_factory, client, flags_client)
        if config.cloud == "azure"
        else cloud_ports(config)
    )
    apply, source = resolve_apply(config, ports.flags)
    report = sweep(
        ports.inventory,
        budget or ports.budget,
        now=now or datetime.now(UTC),
        kill_ratio=config.kill_ratio,
        apply=apply,
        wait=wait,
    )
    report.apply_source = source
    return report
