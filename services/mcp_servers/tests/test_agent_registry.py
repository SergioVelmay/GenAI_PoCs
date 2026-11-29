"""Pasada 6.P1: registros MCP de AWS Agent Registry generados desde los contratos (sin nube).

El `Stubber` de botocore valida cada petición contra el modelo de la API instalada: si un campo
no existe o cambia de forma (como los `optionalValue` de la actualización), el test falla.
"""

from __future__ import annotations

import json
from typing import Any

import boto3
import pytest
from botocore.stub import Stubber

from genaipocs_mcp.auth import SERVER_SCOPES
from genaipocs_mcp.registry import (
    NAMESPACE,
    SERVER_SCHEMA_VERSION,
    TOOLS_SCHEMA_VERSION,
    RecordSpec,
    record_spec,
    server_json,
    sync,
    tools_json,
)

REGISTRY = "rgGenaipocs01"
URL = "https://mcp.genaipocs.example/refunds/mcp"
ARN = f"arn:aws:agent-registry:eu-west-1:000000000000:registry/{REGISTRY}/record/rcGenaipocs1"


@pytest.fixture
def client() -> Any:
    return boto3.client(
        "agent-registry-control",
        region_name="eu-west-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )


def _spec(server: str = "refunds", version: str = "0.1.0") -> RecordSpec:
    return record_spec(server, URL, version=version)


def _listed(record_id: str | None) -> dict[str, Any]:
    if record_id is None:
        return {"registryRecords": []}
    return {
        "registryRecords": [
            {
                "registryArn": f"arn:aws:agent-registry:eu-west-1:000000000000:registry/{REGISTRY}",
                "recordArn": ARN,
                "recordId": record_id,
                "name": "genaipocs-refunds",
                "recordType": "MCP",
                "recordVersion": "0.1.0",
                "status": "APPROVED",
                "createdAt": "2026-11-29T10:00:00Z",
                "updatedAt": "2026-11-29T10:00:00Z",
            }
        ]
    }


def _record(spec: RecordSpec, *, status: str, tools_data: str | None = None) -> dict[str, Any]:
    return {
        "registryArn": f"arn:aws:agent-registry:eu-west-1:000000000000:registry/{REGISTRY}",
        "recordArn": ARN,
        "recordId": "rcGenaipocs1",
        "name": spec.name,
        "description": spec.description,
        "recordType": "MCP",
        "recordVersion": spec.version,
        "status": status,
        "descriptors": {
            "mcpServer": {
                # Otro orden de claves y espacios: lo que cuenta es el JSON, no el texto.
                "data": json.dumps(json.loads(spec.server_data), indent=2),
                "dataSchemaVersion": SERVER_SCHEMA_VERSION,
                "additionalData": {
                    "tools": {
                        "data": tools_data or spec.tools_data,
                        "dataSchemaVersion": TOOLS_SCHEMA_VERSION,
                    }
                },
            }
        },
        "createdAt": "2026-11-29T10:00:00Z",
        "updatedAt": "2026-11-29T10:00:00Z",
    }


def _list_request(name: str = "genaipocs-refunds") -> dict[str, Any]:
    return {"registryId": REGISTRY, "filters": [{"name": "name", "values": [name]}]}


def _get_request() -> dict[str, Any]:
    return {"registryId": REGISTRY, "recordId": "rcGenaipocs1"}


def _submitted() -> dict[str, Any]:
    return {
        "registryArn": f"arn:aws:agent-registry:eu-west-1:000000000000:registry/{REGISTRY}",
        "recordArn": ARN,
        "recordId": "rcGenaipocs1",
        "status": "PENDING_APPROVAL",
        "updatedAt": "2026-11-29T10:00:00Z",
    }


def test_server_json_follows_the_official_mcp_registry_shape() -> None:
    data = server_json("catalog", "https://mcp.genaipocs.example/catalog/mcp", version="0.1.0")

    assert data["$schema"].endswith(f"/{SERVER_SCHEMA_VERSION}/server.schema.json")
    assert data["name"] == f"{NAMESPACE}/catalog"
    assert data["remotes"] == [
        {"type": "streamable-http", "url": "https://mcp.genaipocs.example/catalog/mcp"}
    ]
    with pytest.raises(ValueError, match="HTTPS"):
        server_json("catalog", "http://127.0.0.1:8101/mcp", version="0.1.0")


@pytest.mark.parametrize("server", sorted(SERVER_SCOPES))
def test_tools_come_from_the_versioned_contract(server: str) -> None:
    from genaipocs_mcp.apigee import contract_tools

    tools = tools_json(server)["tools"]

    assert [tool["name"] for tool in tools] == sorted(contract_tools(server))
    assert all({"name", "description", "inputSchema"} <= set(tool) for tool in tools)


def test_destructive_tool_keeps_its_mcp_annotations() -> None:
    (refund,) = tools_json("refunds")["tools"]

    assert refund["name"] == "request_refund"
    assert refund["annotations"]["destructiveHint"] is True


def test_unknown_server_is_rejected() -> None:
    with pytest.raises(ValueError, match="desconocido"):
        record_spec("payments", URL, version="0.1.0")


def test_dry_run_plans_a_create_without_writing(client: Any) -> None:
    with Stubber(client) as stub:
        stub.add_response("list_registry_records", _listed(None), _list_request())

        results = sync(client, REGISTRY, [_spec()], apply=False)

        stub.assert_no_pending_responses()
    assert [(r.server, r.action, r.status) for r in results] == [("refunds", "create", None)]


def test_apply_creates_waits_for_the_draft_and_submits_for_approval(client: Any) -> None:
    spec = _spec()
    naps: list[float] = []
    with Stubber(client) as stub:
        stub.add_response("list_registry_records", _listed(None), _list_request())
        stub.add_response(
            "create_registry_record",
            {"recordArn": ARN, "status": "CREATING"},
            spec.create_request(REGISTRY),
        )
        stub.add_response("get_registry_record", _record(spec, status="CREATING"), _get_request())
        stub.add_response("get_registry_record", _record(spec, status="DRAFT"), _get_request())
        stub.add_response("submit_registry_record_for_approval", _submitted(), _get_request())

        results = sync(client, REGISTRY, [spec], apply=True, sleep=naps.append)

        stub.assert_no_pending_responses()
    assert [(r.action, r.status) for r in results] == [("create", "PENDING_APPROVAL")]
    assert naps == [2.0]


def test_same_contract_is_unchanged_and_not_resubmitted(client: Any) -> None:
    spec = _spec()
    with Stubber(client) as stub:
        stub.add_response("list_registry_records", _listed("rcGenaipocs1"), _list_request())
        stub.add_response("get_registry_record", _record(spec, status="APPROVED"), _get_request())

        results = sync(client, REGISTRY, [spec], apply=True)

        stub.assert_no_pending_responses()
    assert [r.action for r in results] == ["unchanged"]


def test_changed_contract_updates_and_goes_back_to_approval(client: Any) -> None:
    spec = _spec()
    stale_tools = json.dumps({"tools": []})
    with Stubber(client) as stub:
        stub.add_response("list_registry_records", _listed("rcGenaipocs1"), _list_request())
        stub.add_response(
            "get_registry_record",
            _record(spec, status="APPROVED", tools_data=stale_tools),
            _get_request(),
        )
        stub.add_response(
            "update_registry_record",
            {
                "registryArn": f"arn:aws:agent-registry:eu-west-1:000000000000:registry/{REGISTRY}",
                "recordArn": ARN,
                "recordId": "rcGenaipocs1",
                "name": spec.name,
                "recordType": "MCP",
                "recordVersion": spec.version,
                "status": "UPDATING",
                "createdAt": "2026-11-29T10:00:00Z",
                "updatedAt": "2026-11-29T10:00:00Z",
            },
            spec.update_request(REGISTRY, "rcGenaipocs1"),
        )
        stub.add_response("get_registry_record", _record(spec, status="DRAFT"), _get_request())
        stub.add_response("submit_registry_record_for_approval", _submitted(), _get_request())

        results = sync(client, REGISTRY, [spec], apply=True, sleep=lambda _: None)

        stub.assert_no_pending_responses()
    assert [(r.action, r.status) for r in results] == [("update", "PENDING_APPROVAL")]


def test_failed_creation_stops_instead_of_submitting(client: Any) -> None:
    spec = _spec()
    with Stubber(client) as stub:
        stub.add_response("list_registry_records", _listed(None), _list_request())
        stub.add_response("create_registry_record", {"recordArn": ARN, "status": "CREATING"}, None)
        stub.add_response(
            "get_registry_record", _record(spec, status="CREATE_FAILED"), _get_request()
        )

        with pytest.raises(RuntimeError, match="CREATE_FAILED"):
            sync(client, REGISTRY, [spec], apply=True, sleep=lambda _: None)
