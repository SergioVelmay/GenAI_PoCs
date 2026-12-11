"""Una ejecución del barrido en la nube: configuración del entorno → adaptadores → informe.

Lo llama el disparador de la Function App (cada hora); se prueba sin host ni red inyectando la
credencial y el cliente HTTP.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime

import httpx
from azure.core.credentials import TokenCredential

from cloud_sweeper.azure import ArmBudget, ArmInventory
from cloud_sweeper.config import SweeperConfig
from cloud_sweeper.sweep import SweepReport, sweep


def managed_identity(config: SweeperConfig) -> TokenCredential:
    from azure.identity import ManagedIdentityCredential

    return ManagedIdentityCredential(client_id=config.client_id or None)


def run_from_env(
    env: Mapping[str, str],
    *,
    credential_factory: Callable[[SweeperConfig], TokenCredential] = managed_identity,
    client: httpx.Client | None = None,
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
    return sweep(
        inventory,
        budget,
        now=now or datetime.now(UTC),
        kill_ratio=config.kill_ratio,
        apply=config.apply,
        wait=wait,
    )
