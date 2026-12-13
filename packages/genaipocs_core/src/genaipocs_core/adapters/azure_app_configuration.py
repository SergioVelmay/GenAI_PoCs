"""Configuración del entorno desde Azure App Configuration, con Entra ID (fase 14 A.11).

Usa el proveedor oficial (`azure-appconfiguration-provider`, el equivalente en Python de
`Microsoft.Extensions.Configuration.AzureAppConfiguration`): lee todas las claves de una vez,
deserializa las de tipo JSON y resuelve las referencias a Key Vault con la misma identidad.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from genaipocs_core.ports.configuration import ConfigurationUnavailableError

if TYPE_CHECKING:
    from azure.core.credentials import TokenCredential


class AzureAppConfigurationSource:
    def __init__(
        self,
        endpoint: str,
        *,
        label: str = "",
        credential: TokenCredential | None = None,
    ) -> None:
        self._endpoint = endpoint
        self._label = label
        self._credential = credential

    def load(self) -> Mapping[str, object]:
        from azure.appconfiguration.provider import SettingSelector, load
        from azure.core.exceptions import AzureError
        from azure.identity import DefaultAzureCredential

        credential = self._credential or DefaultAzureCredential(
            exclude_interactive_browser_credential=True
        )
        # Primero las claves sin etiqueta (el entorno) y después la variante: el último selector
        # gana, así que la variante pisa al entorno solo en lo que cambia.
        selects = [SettingSelector(key_filter="*")]
        if self._label:
            selects.append(SettingSelector(key_filter="*", label_filter=self._label))
        try:
            provider = load(
                endpoint=self._endpoint,
                credential=credential,
                keyvault_credential=credential,
                selects=selects,
            )
        except (AzureError, ValueError) as error:
            raise ConfigurationUnavailableError(
                f"No se pudo leer App Configuration ({self._endpoint}): {error}"
            ) from error
        return dict(provider)
