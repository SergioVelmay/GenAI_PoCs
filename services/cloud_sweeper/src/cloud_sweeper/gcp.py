"""Adaptadores de GCP del barrido (fase 15.2) por REST, sin `google-cloud-*` ni `google-auth`.

- `AssetInventory`: lista con Cloud Asset Inventory (`searchAllResources`) los recursos del
  proyecto que llevan la etiqueta `layer`, y los borra con la API de cada servicio. GCP no tiene
  un borrado genérico por ID como ARM: el nombre completo del recurso
  (`//run.googleapis.com/projects/p/locations/l/services/s`) se traduce a la URL REST de su
  servicio con una tabla. Un tipo que no está en la tabla no se borra: se informa como rechazado.
- `NotificationBudget`: el gasto llega en el aviso del presupuesto por Pub/Sub (`costAmount` /
  `budgetAmount`). La Budget API no da el gasto actual, así que el disparador por eventos se lo
  pasa al barrido (`run_from_env(env, budget=...)`) y la pasada programada (cada hora) solo mira
  caducidades (`NoBudgetData`).
- Identidad: token OAuth del servidor de metadatos (la cuenta de servicio de Cloud Run) o, en
  local, de `gcloud auth print-access-token` con el perfil aislado y suplantación. Sin claves.

Diferencia con Azure: aquí solo se listan los recursos con `layer`. Sin esa etiqueta, el inventario
del proyecto trae cientos de cosas sin coste ni etiquetas (cuentas de servicio, roles, APIs); un
recurso creado a mano sin etiquetas no aparece, y eso lo cubre el presupuesto.
"""

from __future__ import annotations

import base64
import json
import re
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import httpx

from cloud_sweeper.config import SweeperConfig
from cloud_sweeper.policy import CloudResource
from cloud_sweeper.ports import DeleteRefusedError, SweepPorts

ASSET_API = "https://cloudasset.googleapis.com/v1"
METADATA_TOKEN_URL = (
    "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token"
)
DEFAULT_QUERY = "labels.layer:*"
DEFAULT_BUDGET_NAME = "genaipocs-dev-phase"
PAGE_SIZE = 500
# Margen antes de que caduque el token (dura ~1 h): se pide otro.
TOKEN_MARGIN_S = 300

# Servicio (host del nombre completo) → base de su API REST. La ruta del nombre se añade detrás.
DELETE_ENDPOINTS: Mapping[str, str] = {
    "alloydb.googleapis.com": "https://alloydb.googleapis.com/v1",
    "artifactregistry.googleapis.com": "https://artifactregistry.googleapis.com/v1",
    "cloudfunctions.googleapis.com": "https://cloudfunctions.googleapis.com/v2",
    "cloudscheduler.googleapis.com": "https://cloudscheduler.googleapis.com/v1",
    "cloudsql.googleapis.com": "https://sqladmin.googleapis.com/v1",
    "compute.googleapis.com": "https://compute.googleapis.com/compute/v1",
    "container.googleapis.com": "https://container.googleapis.com/v1",
    "eventarc.googleapis.com": "https://eventarc.googleapis.com/v1",
    "firestore.googleapis.com": "https://firestore.googleapis.com/v1",
    "managedkafka.googleapis.com": "https://managedkafka.googleapis.com/v1",
    "memorystore.googleapis.com": "https://memorystore.googleapis.com/v1",
    "pubsub.googleapis.com": "https://pubsub.googleapis.com/v1",
    "redis.googleapis.com": "https://redis.googleapis.com/v1",
    "run.googleapis.com": "https://run.googleapis.com/v2",
    "secretmanager.googleapis.com": "https://secretmanager.googleapis.com/v1",
    "storage.googleapis.com": "https://storage.googleapis.com/storage/v1/b",
    "workflows.googleapis.com": "https://workflows.googleapis.com/v1",
}
# Servicios con endpoint regional: el host lleva la ubicación del recurso.
REGIONAL_ENDPOINTS: Mapping[str, str] = {
    "aiplatform.googleapis.com": "https://{location}-aiplatform.googleapis.com/v1",
    "discoveryengine.googleapis.com": "https://{location}-discoveryengine.googleapis.com/v1",
}
# Nunca, aunque alguien le ponga `layer=ephemeral`: el barrido no borra el proyecto.
NEVER_DELETE = frozenset({"cloudresourcemanager.googleapis.com/Project"})

_FULL_NAME = re.compile(r"//(?P<host>[a-z0-9.-]+)/(?P<path>.+)")
_LOCATION = re.compile(r"/locations/(?P<location>[a-z0-9-]+)/")
_PROJECT_NUMBER = re.compile(r"\b\d{10,}\b")


def mask(text: str) -> str:
    """Quita números de proyecto (y de cuenta) de los mensajes de error que van al log."""
    return _PROJECT_NUMBER.sub("<n>", text)


def delete_url(resource: CloudResource) -> str:
    """URL REST del borrado a partir del nombre completo; `DeleteRefusedError` si no se sabe."""
    if resource.type in NEVER_DELETE:
        raise DeleteRefusedError(f"tipo protegido: {resource.type}")
    match = _FULL_NAME.fullmatch(resource.id)
    if match is None:
        raise DeleteRefusedError(f"nombre de recurso no reconocido: {resource.name}")
    host, path = match["host"], match["path"]
    if base := DELETE_ENDPOINTS.get(host):
        return f"{base}/{path}"
    if template := REGIONAL_ENDPOINTS.get(host):
        location = _LOCATION.search(f"/{path}/")
        if location is None:
            raise DeleteRefusedError(f"sin ubicación en el nombre: {resource.name}")
        if location["location"] == "global":
            return f"https://{host}/v1/{path}"
        return f"{template.format(location=location['location'])}/{path}"
    raise DeleteRefusedError(f"tipo sin borrado conocido: {resource.type}")


class MetadataToken:
    """Token de la cuenta de servicio del servicio de Cloud Run (servidor de metadatos)."""

    def __init__(
        self, client: httpx.Client | None = None, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._client = client or httpx.Client(timeout=10)
        self._clock = clock
        self._token = ""
        self._expires_at = 0.0

    def __call__(self) -> str:
        if self._clock() >= self._expires_at:
            response = self._client.get(METADATA_TOKEN_URL, headers={"Metadata-Flavor": "Google"})
            response.raise_for_status()
            body = response.json()
            self._token = body["access_token"]
            self._expires_at = self._clock() + int(body["expires_in"]) - TOKEN_MARGIN_S
        return self._token


class GcloudToken:
    """Token de `gcloud` en local (perfil aislado con `CLOUDSDK_CONFIG`), con suplantación."""

    def __init__(
        self,
        impersonate: str = "",
        run: Callable[[list[str]], str] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._impersonate = impersonate
        self._run = run or _run_command
        self._clock = clock
        self._token = ""
        self._expires_at = 0.0

    def __call__(self) -> str:
        if self._clock() >= self._expires_at:
            gcloud = "gcloud.cmd" if sys.platform == "win32" else "gcloud"
            command = [gcloud, "auth", "print-access-token"]
            if self._impersonate:
                command.append(f"--impersonate-service-account={self._impersonate}")
            self._token = self._run(command).strip()
            self._expires_at = self._clock() + 3600 - TOKEN_MARGIN_S
        return self._token


def _run_command(command: list[str]) -> str:
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout


class _GcpClient:
    def __init__(self, token: Callable[[], str], client: httpx.Client | None = None) -> None:
        self._token = token
        self._client = client or httpx.Client(timeout=60)

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._token()}"}
        return self._client.request(method, url, headers=headers, **kwargs)


class AssetInventory:
    def __init__(
        self,
        *,
        project: str,
        token: Callable[[], str],
        query: str = DEFAULT_QUERY,
        client: httpx.Client | None = None,
    ) -> None:
        self._gcp = _GcpClient(token, client)
        self._url = f"{ASSET_API}/projects/{project}:searchAllResources"
        self._query = query

    def list_resources(self) -> list[CloudResource]:
        resources: list[CloudResource] = []
        params: dict[str, str | int] = {"query": self._query, "pageSize": PAGE_SIZE}
        while True:
            response = self._gcp.request("GET", self._url, params=params)
            response.raise_for_status()
            body = response.json()
            resources.extend(
                CloudResource(
                    id=item["name"],
                    name=item.get("displayName") or item["name"].rsplit("/", 1)[-1],
                    type=item["assetType"],
                    tags=item.get("labels") or {},
                )
                for item in body.get("results", [])
            )
            token = body.get("nextPageToken")
            if not token:
                return resources
            params["pageToken"] = token

    def delete(self, resource: CloudResource) -> None:
        response = self._gcp.request("DELETE", delete_url(resource))
        if response.status_code in (200, 202, 204, 404):
            return  # 200 con operación larga: el borrado sigue en la nube. 404: ya no está.
        raise DeleteRefusedError(f"HTTP {response.status_code}: {_error(response)}")


def _error(response: httpx.Response) -> str:
    try:
        error = response.json().get("error", {})
        text = f"{error.get('status', '')} {error.get('message', '')}".strip()
    except ValueError:
        text = response.text
    return mask(text)[:300]


@dataclass(frozen=True, slots=True)
class BudgetNotification:
    """Aviso programático del presupuesto (`schemaVersion` 1.0): gasto del periodo en curso."""

    budget_name: str
    cost: float
    amount: float
    currency: str = ""

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> BudgetNotification:
        return cls(
            budget_name=str(data["budgetDisplayName"]),
            cost=float(data["costAmount"]),
            amount=float(data["budgetAmount"]),
            currency=str(data.get("currencyCode", "")),
        )

    @classmethod
    def from_push(cls, envelope: Mapping[str, Any]) -> BudgetNotification:
        """Mensaje de una suscripción push de Pub/Sub: `{"message": {"data": <base64>}}`."""
        data = base64.b64decode(envelope["message"]["data"])
        return cls.from_data(json.loads(data))


class NotificationBudget:
    """`BudgetReader` con el gasto que trae el aviso; `None` si es de otro presupuesto."""

    def __init__(self, notification: BudgetNotification, budget_name: str) -> None:
        self._notification = notification
        self._budget_name = budget_name

    def spend_ratio(self) -> float | None:
        n = self._notification
        if n.budget_name != self._budget_name or n.amount <= 0:
            return None
        return n.cost / n.amount


class NoBudgetData:
    """La pasada programada no tiene el gasto (la Budget API no lo da): solo caducidades."""

    def spend_ratio(self) -> float | None:
        return None


def token_source(config: SweeperConfig) -> Callable[[], str]:
    if config.setting("GCP_TOKEN_SOURCE", "metadata") == "gcloud":
        return GcloudToken(config.setting("GCP_IMPERSONATE", ""))
    return MetadataToken()


def build_ports(
    config: SweeperConfig,
    *,
    token: Callable[[], str] | None = None,
    client: httpx.Client | None = None,
) -> SweepPorts:
    """Contrato del núcleo multinube (`runner.cloud_ports`): inventario y presupuesto de GCP."""
    inventory = AssetInventory(
        project=config.setting("GCP_PROJECT"),
        token=token or token_source(config),
        query=config.setting("GCP_ASSET_QUERY", DEFAULT_QUERY),
        client=client,
    )
    return SweepPorts(inventory, NoBudgetData())


def budget_from_push(config: SweeperConfig, envelope: Mapping[str, Any]) -> NotificationBudget:
    """El disparador de Pub/Sub: el gasto del aviso, solo si es del presupuesto de la fase."""
    name = config.setting("GCP_BUDGET_NAME", DEFAULT_BUDGET_NAME)
    return NotificationBudget(BudgetNotification.from_push(envelope), name)
