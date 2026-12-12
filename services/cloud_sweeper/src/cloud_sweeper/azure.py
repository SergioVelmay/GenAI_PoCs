"""Adaptadores de Azure del barrido por la API REST de Resource Manager (sin `azure-mgmt-*`).

- `ArmInventory`: lista los recursos del grupo con sus etiquetas y los borra por ID. ARM exige la
  `api-version` de cada tipo: se pide al proveedor (`Microsoft.Search`, ...) y se usa la última
  estable, igual que hace `az resource delete`.
- `AppConfigFlags` (14 A.11): estado de un feature flag de App Configuration por su REST de
  datos, con Entra ID.
- `ArmBudget`: lee `currentSpend` del presupuesto del grupo. Es la "acción del presupuesto" sin
  endpoint de entrada: la acción de Functions de un action group guarda la URL con la clave de la
  función, y aquí el barrido pregunta cada hora en lugar de esperar a que le llamen.

Identidad: cualquier `TokenCredential` (identidad gestionada en la Function App; la sesión de
`az` en la CLI local). Los mensajes de error se guardan sin GUID (IDs de suscripción).
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote

import httpx
from azure.core.credentials import TokenCredential

from cloud_sweeper.policy import CloudResource
from cloud_sweeper.ports import DeleteRefusedError

ARM = "https://management.azure.com"
SCOPE = f"{ARM}/.default"
RESOURCES_API = "2021-04-01"
BUDGETS_API = "2023-05-01"
APP_CONFIG_SCOPE = "https://azconfig.io/.default"
APP_CONFIG_API = "2023-11-01"
FEATURE_FLAG_PREFIX = ".appconfig.featureflag/"
_GUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)


def mask(text: str) -> str:
    return _GUID.sub("<id>", text)


class _ArmClient:
    def __init__(self, credential: TokenCredential, client: httpx.Client | None = None) -> None:
        self._credential = credential
        self._client = client or httpx.Client(base_url=ARM, timeout=60)

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        token = self._credential.get_token(SCOPE).token
        headers = {"Authorization": f"Bearer {token}"}
        return self._client.request(method, url, headers=headers, **kwargs)


class ArmInventory:
    def __init__(
        self,
        *,
        subscription_id: str,
        resource_group: str,
        credential: TokenCredential,
        client: httpx.Client | None = None,
    ) -> None:
        self._arm = _ArmClient(credential, client)
        self._subscription = f"/subscriptions/{subscription_id}"
        self._group = f"{self._subscription}/resourceGroups/{resource_group}"
        self._api_versions: dict[str, str] = {}

    def list_resources(self) -> list[CloudResource]:
        resources: list[CloudResource] = []
        url: str | None = f"{self._group}/resources?api-version={RESOURCES_API}"
        while url:
            response = self._arm.request("GET", url)
            response.raise_for_status()
            body = response.json()
            resources.extend(
                CloudResource(
                    id=item["id"],
                    name=item["name"],
                    type=item["type"],
                    tags=item.get("tags") or {},
                )
                for item in body.get("value", [])
            )
            url = body.get("nextLink")
        return resources

    def delete(self, resource: CloudResource) -> None:
        version = self._api_version(resource.type)
        response = self._arm.request("DELETE", f"{resource.id}?api-version={version}")
        if response.status_code in (200, 202, 204, 404):
            return  # 404: ya no está (lo borró otra pasada o Terraform).
        raise DeleteRefusedError(f"HTTP {response.status_code}: {_error(response)}")

    def _api_version(self, resource_type: str) -> str:
        key = resource_type.lower()
        if key not in self._api_versions:
            namespace, _, type_name = resource_type.partition("/")
            response = self._arm.request(
                "GET", f"{self._subscription}/providers/{namespace}?api-version={RESOURCES_API}"
            )
            response.raise_for_status()
            for entry in response.json().get("resourceTypes", []):
                if entry["resourceType"].lower() == type_name.lower():
                    self._api_versions[key] = latest_stable(entry["apiVersions"])
                    break
            else:
                raise DeleteRefusedError(f"tipo sin api-version conocida: {resource_type}")
        return self._api_versions[key]


class ArmBudget:
    def __init__(
        self,
        *,
        subscription_id: str,
        resource_group: str,
        budget_name: str,
        credential: TokenCredential,
        client: httpx.Client | None = None,
    ) -> None:
        self._arm = _ArmClient(credential, client)
        self._url = (
            f"/subscriptions/{subscription_id}/resourceGroups/{resource_group}"
            f"/providers/Microsoft.Consumption/budgets/{budget_name}?api-version={BUDGETS_API}"
        )

    def spend_ratio(self) -> float | None:
        response = self._arm.request("GET", self._url)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        properties = response.json()["properties"]
        amount = float(properties["amount"])
        spent = float((properties.get("currentSpend") or {}).get("amount", 0.0))
        return spent / amount if amount > 0 else None


def latest_stable(versions: list[str]) -> str:
    """La `api-version` más reciente sin sufijo (`-preview`); si solo hay previas, la última."""
    stable = [v for v in versions if len(v) == len("2025-01-01")]
    return max(stable or versions)


def _error(response: httpx.Response) -> str:
    try:
        error = response.json().get("error", {})
        text = f"{error.get('code', '')} {error.get('message', '')}".strip()
    except ValueError:
        text = response.text
    return mask(text)[:300]


class AppConfigFlags:
    """Feature flags de App Configuration: la clave `.appconfig.featureflag/<nombre>` sin
    etiqueta, cuyo valor es un JSON con `enabled`. Rol: App Configuration Data Reader."""

    def __init__(
        self,
        *,
        endpoint: str,
        credential: TokenCredential,
        client: httpx.Client | None = None,
    ) -> None:
        self._endpoint = endpoint.rstrip("/")
        self._credential = credential
        self._client = client or httpx.Client(timeout=30)

    def is_enabled(self, name: str) -> bool | None:
        key = quote(FEATURE_FLAG_PREFIX + name, safe="")
        token = self._credential.get_token(APP_CONFIG_SCOPE).token
        response = self._client.get(
            f"{self._endpoint}/kv/{key}?api-version={APP_CONFIG_API}",
            headers={"Authorization": f"Bearer {token}"},
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return bool(json.loads(response.json()["value"]).get("enabled", False))
