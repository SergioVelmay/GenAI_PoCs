"""Registro de los servidores MCP en AWS Agent Registry (pasada 6.P1, carril A en AWS).

Mismo papel que Agent Registry en GCP (6.G3) y API Center en Azure (`api_center.tf`): un catálogo
gobernado de qué servidores existen, dónde están y qué tools ofrecen. Terraform crea el registro
(`aws_agentregistry_registry`), pero no sus registros: los genera este módulo desde los contratos
versionados (`contracts/*.json`), así que cambiar una tool exige `--update` del contrato y volver a
sincronizar, nunca editar dos listas.

Cada servidor es un registro `MCP` con el descriptor `mcpServer`:

- `data`: el `server.json` del registro oficial de MCP (esquema `2025-12-11`) con el *remote*
  Streamable HTTP del servidor.
- `additionalData.tools`: las tools del contrato (esquema de la especificación `2025-11-25`).

El ciclo de vida lo pone el registro: borrador → pendiente de aprobación → aprobado. Este módulo
crea o actualiza el borrador y lo envía a aprobación; **aprobar es de una persona** (curador), salvo
que Terraform active `auto_approval`. Solo los aprobados aparecen en las búsquedas de los agentes.

    uv run python -m genaipocs_mcp.registry --registry-id <id> --url catalog=https://... [--apply]

Sin `--apply` solo muestra el plan (crear, actualizar o sin cambios) y no llama a la API.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Any, Literal

from genaipocs_core.config import get_settings
from genaipocs_mcp.auth import SERVER_SCOPES
from genaipocs_mcp.contracts import CONTRACTS_DIR

SERVER_SCHEMA_VERSION = "2025-12-11"
TOOLS_SCHEMA_VERSION = "2025-11-25"
SERVER_SCHEMA_URL = (
    f"https://static.modelcontextprotocol.io/schemas/{SERVER_SCHEMA_VERSION}/server.schema.json"
)
# Espacio de nombres DNS inverso que exige `server.json` (`<namespace>/<servidor>`).
NAMESPACE = "com.genaipocs"
_TOOL_FIELDS = ("name", "title", "description", "inputSchema", "annotations")
_IN_PROGRESS = frozenset({"CREATING", "UPDATING"})
_FAILED = frozenset({"CREATE_FAILED", "UPDATE_FAILED"})

Action = Literal["create", "update", "unchanged"]


def record_name(server: str) -> str:
    return f"genaipocs-{server}"


def server_json(server: str, url: str, *, version: str) -> dict[str, Any]:
    """`server.json` del servidor con su endpoint remoto (sin paquetes: no se instala en local)."""
    if not url.startswith("https://"):
        raise ValueError(f"URL del servidor {server} sin HTTPS: {url}")
    return {
        "$schema": SERVER_SCHEMA_URL,
        "name": f"{NAMESPACE}/{server}",
        "title": f"Genaipocs {server}",
        "description": f"Servidor MCP {server} de Genaipocs (OAuth 2.1, un audience por servidor).",
        "version": version,
        "remotes": [{"type": "streamable-http", "url": url}],
    }


def tools_json(server: str, contracts_dir: Path = CONTRACTS_DIR) -> dict[str, Any]:
    contract: dict[str, Any] = json.loads(
        (contracts_dir / f"{server}.json").read_text(encoding="utf-8")
    )
    return {
        "tools": [
            {k: tool[k] for k in _TOOL_FIELDS if k in tool}
            for tool in sorted(contract["tools"], key=lambda tool: tool["name"])
        ]
    }


def _dump(data: Mapping[str, Any]) -> str:
    # Serialización estable: el mismo contrato produce el mismo texto (y no hay cambios espurios).
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class RecordSpec:
    """Lo que debe haber en el registro para un servidor."""

    server: str
    name: str
    display_name: str
    description: str
    version: str
    server_data: str
    tools_data: str

    def create_request(self, registry_id: str) -> dict[str, Any]:
        return {
            "registryId": registry_id,
            "name": self.name,
            "displayName": self.display_name,
            "description": self.description,
            "recordType": "MCP",
            "recordVersion": self.version,
            "descriptors": {
                "mcpServer": {
                    "data": self.server_data,
                    "dataSchemaVersion": SERVER_SCHEMA_VERSION,
                    "additionalData": {
                        "tools": {
                            "data": self.tools_data,
                            "dataSchemaVersion": TOOLS_SCHEMA_VERSION,
                        }
                    },
                }
            },
        }

    def update_request(self, registry_id: str, record_id: str) -> dict[str, Any]:
        # La API de actualización envuelve cada campo opcional en `optionalValue`.
        return {
            "registryId": registry_id,
            "recordId": record_id,
            "displayName": {"optionalValue": self.display_name},
            "description": {"optionalValue": self.description},
            "recordVersion": self.version,
            "descriptors": {
                "optionalValue": {
                    "mcpServer": {
                        "optionalValue": {
                            "data": {"optionalValue": self.server_data},
                            "dataSchemaVersion": {"optionalValue": SERVER_SCHEMA_VERSION},
                            "additionalData": {
                                "optionalValue": {
                                    "tools": {
                                        "optionalValue": {
                                            "data": {"optionalValue": self.tools_data},
                                            "dataSchemaVersion": {
                                                "optionalValue": TOOLS_SCHEMA_VERSION
                                            },
                                        }
                                    }
                                }
                            },
                        }
                    }
                }
            },
        }

    def matches(self, record: Mapping[str, Any]) -> bool:
        """¿El registro (`GetRegistryRecord`) ya tiene este contenido? Compara JSON, no texto."""
        mcp = record.get("descriptors", {}).get("mcpServer", {})
        tools = mcp.get("additionalData", {}).get("tools", {})
        try:
            same_data = json.loads(mcp.get("data", "null")) == json.loads(self.server_data)
            same_tools = json.loads(tools.get("data", "null")) == json.loads(self.tools_data)
        except json.JSONDecodeError:
            return False
        return (
            same_data
            and same_tools
            and record.get("recordVersion") == self.version
            and record.get("description") == self.description
        )


def record_spec(
    server: str, url: str, *, version: str, contracts_dir: Path = CONTRACTS_DIR
) -> RecordSpec:
    if server not in SERVER_SCOPES:
        raise ValueError(f"Servidor desconocido: {server} (válidos: {', '.join(SERVER_SCOPES)})")
    tools = tools_json(server, contracts_dir)
    names = ", ".join(tool["name"] for tool in tools["tools"])
    return RecordSpec(
        server=server,
        name=record_name(server),
        display_name=f"Genaipocs {server}",
        description=f"Servidor MCP {server} de Genaipocs. Tools: {names}.",
        version=version,
        server_data=_dump(server_json(server, url, version=version)),
        tools_data=_dump(tools),
    )


@dataclass(frozen=True, slots=True)
class SyncResult:
    server: str
    action: Action
    status: str | None = None  # Estado tras enviarlo a aprobación (solo con `apply`).


def _find_record(client: Any, registry_id: str, name: str) -> str | None:
    paginator = client.get_paginator("list_registry_records")
    pages = paginator.paginate(registryId=registry_id, filters=[{"name": "name", "values": [name]}])
    for record in pages.search("registryRecords[]"):
        if record["name"] == name:
            return str(record["recordId"])
    return None


def _wait_settled(
    client: Any,
    registry_id: str,
    record_id: str,
    *,
    sleep: Callable[[float], None],
    attempts: int = 30,
    delay_s: float = 2.0,
) -> str:
    """Crear y actualizar son asíncronos (`CREATING`/`UPDATING`): hay que esperar al borrador."""
    for _ in range(attempts):
        record = client.get_registry_record(registryId=registry_id, recordId=record_id)
        status = str(record["status"])
        if status in _FAILED:
            raise RuntimeError(f"El registro {record_id} quedó en {status}")
        if status not in _IN_PROGRESS:
            return status
        sleep(delay_s)
    raise TimeoutError(f"El registro {record_id} sigue en curso tras {attempts} intentos")


def sync(
    client: Any,
    registry_id: str,
    specs: list[RecordSpec],
    *,
    apply: bool,
    sleep: Callable[[float], None] = time.sleep,
) -> list[SyncResult]:
    """Crea o actualiza cada registro y lo envía a aprobación. Sin `apply`, solo el plan.

    `client` es un cliente `agent-registry-control` de boto3 (síncrono: es un script, sin bucle).
    """
    results = []
    for spec in specs:
        record_id = _find_record(client, registry_id, spec.name)
        if record_id is None:
            action: Action = "create"
        else:
            current = client.get_registry_record(registryId=registry_id, recordId=record_id)
            action = "unchanged" if spec.matches(current) else "update"
        if not apply or action == "unchanged":
            results.append(SyncResult(spec.server, action))
            continue
        if record_id is None:
            created = client.create_registry_record(**spec.create_request(registry_id))
            record_id = str(created["recordArn"]).rsplit("/", 1)[-1]
        else:
            client.update_registry_record(**spec.update_request(registry_id, record_id))
        _wait_settled(client, registry_id, record_id, sleep=sleep)
        submitted = client.submit_registry_record_for_approval(
            registryId=registry_id, recordId=record_id
        )
        results.append(SyncResult(spec.server, action, str(submitted["status"])))
    return results


def _parse_urls(values: list[str]) -> dict[str, str]:
    urls = {}
    for value in values:
        server, sep, url = value.partition("=")
        if not sep:
            raise argparse.ArgumentTypeError(f"--url espera servidor=https://...: {value}")
        urls[server] = url
    return urls


def main() -> int:
    parser = argparse.ArgumentParser(description="Registros MCP en AWS Agent Registry (6.P1)")
    parser.add_argument("--registry-id", required=True, help="terraform output agent_registry_id")
    parser.add_argument(
        "--url", action="append", default=[], help="servidor=https://.../mcp (una por servidor)"
    )
    parser.add_argument("--apply", action="store_true", help="Llama a la API (sin él, dry-run)")
    args = parser.parse_args()

    urls = _parse_urls(args.url)
    if not urls:
        parser.error("Hace falta al menos un --url servidor=https://...")
    version = package_version("mcp-servers")
    specs = [record_spec(server, url, version=version) for server, url in sorted(urls.items())]

    import boto3

    bedrock = get_settings().bedrock
    session = boto3.Session(profile_name=bedrock.profile or None, region_name=bedrock.region)
    client = session.client("agent-registry-control")
    results = sync(client, args.registry_id, specs, apply=args.apply)
    for result in results:
        status = f" → {result.status}" if result.status else ""
        print(f"{result.server}: {result.action}{status}")
    if not args.apply:
        print("dry-run: añade --apply para escribir en el registro", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
