"""Caso de uso del barrido: lista, decide con la política y, solo con `apply`, borra.

Sin `apply` es un simulacro (lo que se usa al cerrar una sesión para comprobar que solo queda la
base). Los borrados rechazados (un recurso que otro aún usa) se reintentan en pasadas sucesivas:
el orden de dependencias no se calcula, se deja que la nube lo diga.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from cloud_sweeper.policy import Decision, budget_exceeded, classify
from cloud_sweeper.ports import BudgetReader, DeleteRefusedError, ResourceInventory


@dataclass(slots=True)
class SweepReport:
    apply: bool
    budget_exceeded: bool
    spend_ratio: float | None
    decisions: list[Decision] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    refused: dict[str, str] = field(default_factory=dict)
    # 14 A.11: de dónde salió `apply`: `env` (ajuste de la app) o `flag` (App Configuration).
    apply_source: str = "env"

    @property
    def to_delete(self) -> list[Decision]:
        return [d for d in self.decisions if d.delete]

    def summary(self) -> dict[str, object]:
        """Resumen para el log: recuentos por motivo y nombres, nunca IDs completos."""
        return {
            "apply": self.apply,
            "apply_source": self.apply_source,
            "budget_exceeded": self.budget_exceeded,
            "spend_ratio": None if self.spend_ratio is None else round(self.spend_ratio, 4),
            "reasons": dict(Counter(str(d.reason) for d in self.decisions)),
            "to_delete": sorted(d.resource.name for d in self.to_delete),
            "deleted": sorted(self.deleted),
            "refused": dict(sorted(self.refused.items())),
        }


def sweep(
    inventory: ResourceInventory,
    budget: BudgetReader,
    *,
    now: datetime,
    kill_ratio: float,
    apply: bool,
    passes: int = 3,
    wait: Callable[[], None] = lambda: None,
) -> SweepReport:
    ratio = budget.spend_ratio()
    exceeded = budget_exceeded(ratio, kill_ratio=kill_ratio)
    resources = inventory.list_resources()
    report = SweepReport(apply=apply, budget_exceeded=exceeded, spend_ratio=ratio)
    report.decisions = [classify(r, now=now, budget_exceeded=exceeded) for r in resources]
    if not apply:
        return report

    pending = [d.resource for d in report.to_delete]
    for attempt in range(passes):
        refused = []
        for resource in pending:
            try:
                inventory.delete(resource)
            except DeleteRefusedError as error:
                refused.append(resource)
                report.refused[resource.name] = str(error)
            else:
                report.deleted.append(resource.name)
                report.refused.pop(resource.name, None)
        pending = refused
        if not pending:
            break
        if attempt < passes - 1:
            wait()
    return report
