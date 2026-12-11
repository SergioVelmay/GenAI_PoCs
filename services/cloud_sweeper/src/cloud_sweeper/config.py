"""Configuración del barrido desde el entorno (app settings de la Function App o el shell).

Sin Pydantic: el paquete que se despliega en Functions debe ser pequeño (como `review_functions`).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

PREFIX = "SWEEPER__"


@dataclass(frozen=True, slots=True)
class SweeperConfig:
    subscription_id: str
    resource_group: str
    budget_name: str
    kill_ratio: float = 0.9
    # Simulacro por defecto: borrar exige activarlo de forma explícita.
    apply: bool = False
    # Identidad gestionada asignada por el usuario (su client id); vacío = la del sistema.
    client_id: str = ""

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> SweeperConfig:
        def get(name: str, default: str | None = None) -> str:
            value = env.get(PREFIX + name, default)
            if value is None:
                raise KeyError(f"falta {PREFIX}{name}")
            return value

        kill_ratio = float(get("KILL_RATIO", "0.9"))
        if not 0 < kill_ratio <= 2:
            raise ValueError(f"{PREFIX}KILL_RATIO fuera de rango (0, 2]: {kill_ratio}")
        return cls(
            subscription_id=get("SUBSCRIPTION_ID"),
            resource_group=get("RESOURCE_GROUP"),
            budget_name=get("BUDGET_NAME"),
            kill_ratio=kill_ratio,
            apply=get("APPLY", "false").strip().lower() == "true",
            client_id=get("CLIENT_ID", ""),
        )
