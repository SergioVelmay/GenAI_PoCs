"""Puerto de la configuración remota del entorno (fase 14 A.11).

Un almacén de configuración por entorno (App Configuration en Azure; Parameter Store o AppConfig en
AWS; Parameter Manager en GCP) con claves jerárquicas separadas por ":" (`AZURE_SEARCH:ENDPOINT`,
la variable de entorno `AZURE_SEARCH__ENDPOINT`). Los secretos que no pueden ser identidad
(Entra ID, IAM) son referencias a su almacén de secretos (Key Vault, Secrets Manager, Secret
Manager) y llegan ya resueltos: quien lee la configuración no distingue una clave de un secreto.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

# Separador jerárquico de las claves (convención de App Configuration y de .NET).
KEY_SEPARATOR = ":"


class ConfigurationUnavailableError(Exception):
    """No se pudo leer el almacén. La app no arranca: seguir con el `.env` o los valores por
    defecto podría apuntar a otro entorno sin que nadie lo note."""


class ConfigurationSource(Protocol):
    def load(self) -> Mapping[str, object]:
        """Todas las claves del entorno (con las referencias a secretos ya resueltas). Los valores
        planos son `str`; los de tipo JSON llegan ya deserializados (listas, objetos)."""
        ...
