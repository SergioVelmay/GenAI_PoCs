"""Configuración del barrido desde el entorno (app settings de la Function App o el shell).

Sin Pydantic: el paquete que se despliega en Functions debe ser pequeño (como `review_functions`).

Multinube (checkpoint S→13): `SWEEPER__CLOUD` elige el adaptador (`azure` por defecto, para que
el despliegue de la 14 A siga igual). Las claves de Azure solo son obligatorias en Azure; las de
cada otra nube las lee su adaptador con `setting()`, sin tocar este módulo.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field

PREFIX = "SWEEPER__"
# 14 A.11: si el host no puede resolver una referencia (rol, clave que falta), deja el texto.
UNRESOLVED_REFERENCE = "@Microsoft.AppConfiguration("
DEFAULT_KILL_RATIO = 0.9
CLOUDS = frozenset({"azure", "aws", "gcp"})

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SweeperConfig:
    # Solo Azure: suscripción, grupo de recursos y presupuesto que lee el barrido.
    subscription_id: str = ""
    resource_group: str = ""
    budget_name: str = ""
    kill_ratio: float = DEFAULT_KILL_RATIO
    # Simulacro por defecto: borrar exige activarlo de forma explícita.
    apply: bool = False
    # Identidad gestionada asignada por el usuario (su client id); vacío = la del sistema.
    client_id: str = ""
    # 14 A.11: feature flag de App Configuration que manda sobre `apply` si se puede leer.
    app_config_endpoint: str = ""
    apply_flag: str = "sweeper-apply"
    cloud: str = "azure"
    # Todas las variables `SWEEPER__*` sin el prefijo: cada adaptador lee las suyas.
    settings: Mapping[str, str] = field(default_factory=dict)

    def setting(self, name: str, default: str | None = None) -> str:
        """Ajuste propio de un adaptador (`SWEEPER__<name>`); sin valor ni defecto, `KeyError`."""
        value = self.settings.get(name, default)
        if value is None:
            raise KeyError(f"falta {PREFIX}{name}")
        return value

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> SweeperConfig:
        def get(name: str, default: str | None = None) -> str:
            value = env.get(PREFIX + name, default)
            if value is None:
                raise KeyError(f"falta {PREFIX}{name}")
            return value

        cloud = get("CLOUD", "azure").strip().lower()
        if cloud not in CLOUDS:
            raise ValueError(f"{PREFIX}CLOUD desconocida: {cloud} (válidas: {sorted(CLOUDS)})")
        # Lo que solo existe en Azure es obligatorio allí y opcional en el resto.
        azure_only: str | None = None if cloud == "azure" else ""

        raw_ratio = get("KILL_RATIO", str(DEFAULT_KILL_RATIO))
        if raw_ratio.startswith(UNRESOLVED_REFERENCE):
            # Una red de seguridad que no arranca no protege: umbral por defecto y aviso en el log.
            logger.error(
                "sweeper: %sKILL_RATIO sin resolver; umbral %s", PREFIX, DEFAULT_KILL_RATIO
            )
            raw_ratio = str(DEFAULT_KILL_RATIO)
        kill_ratio = float(raw_ratio)
        if not 0 < kill_ratio <= 2:
            raise ValueError(f"{PREFIX}KILL_RATIO fuera de rango (0, 2]: {kill_ratio}")
        return cls(
            subscription_id=get("SUBSCRIPTION_ID", azure_only),
            resource_group=get("RESOURCE_GROUP", azure_only),
            budget_name=get("BUDGET_NAME", azure_only),
            kill_ratio=kill_ratio,
            apply=get("APPLY", "false").strip().lower() == "true",
            client_id=get("CLIENT_ID", ""),
            app_config_endpoint=get("APP_CONFIG_ENDPOINT", ""),
            apply_flag=get("APPLY_FLAG", "sweeper-apply"),
            cloud=cloud,
            settings={
                key.removeprefix(PREFIX): value
                for key, value in env.items()
                if key.startswith(PREFIX)
            },
        )
