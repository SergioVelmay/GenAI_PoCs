"""Puertos del barrido: qué necesita de cada nube (listar, borrar y leer el presupuesto)."""

from __future__ import annotations

from typing import NamedTuple, Protocol

from cloud_sweeper.policy import CloudResource


class DeleteRefusedError(Exception):
    """La nube rechaza el borrado por ahora (dependencias, operación en curso): se reintenta."""


class ResourceInventory(Protocol):
    def list_resources(self) -> list[CloudResource]: ...

    def delete(self, resource: CloudResource) -> None:
        """Pide el borrado. Asíncrono en la nube: el recurso puede seguir listado un rato."""
        ...


class BudgetReader(Protocol):
    def spend_ratio(self) -> float | None:
        """Gasto actual / importe del presupuesto (0,5 = mitad); `None` si no hay presupuesto."""
        ...


class FeatureFlags(Protocol):
    def is_enabled(self, name: str) -> bool | None:
        """Estado del flag; `None` si no existe. Un error de red o de permisos se propaga."""
        ...


class SweepPorts(NamedTuple):
    """Lo que el adaptador de una nube entrega al barrido (`build_ports` de su módulo)."""

    inventory: ResourceInventory
    budget: BudgetReader
    flags: FeatureFlags | None = None
