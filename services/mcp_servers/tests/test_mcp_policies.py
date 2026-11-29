"""Pasada 6.P2: política por tool y por argumento desde una fuente única (sin nube).

La tabla `CASES` es la semántica común; el evaluador de Python la cumple y los generadores (Cedar,
APIM, Apigee) se comprueban por estructura: no hay intérprete de Cedar ni de C# en local, y su
validación real va a pendientes-cloud.md.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import pytest

from genaipocs_mcp.apigee import TOOL_VARIABLE, bundle_files, contract_tools
from genaipocs_mcp.auth import SERVER_SCOPES
from genaipocs_mcp.contracts import CONTRACTS_DIR
from genaipocs_mcp.policies import (
    APIGEE_DENY,
    APIGEE_EXTRACT,
    GATEWAY_ARN,
    PolicySet,
    apigee_policy,
    apim_fragments,
    cedar_policies,
    generated_files,
    load_policies,
)
from genaipocs_mcp.third_party import PROVIDER as PARTNER

ALL_SCOPES = ["catalog:read", "orders:read", "refunds:write"]

CASES: list[tuple[str, list[str] | None, dict[str, Any], bool, str]] = [
    ("get_event", ALL_SCOPES, {"event_id": "evt_1"}, True, ""),
    ("search_events", ALL_SCOPES, {"city": "Madrid", "limit": 5}, True, ""),
    ("search_events", ALL_SCOPES, {"city": "Madrid"}, True, ""),  # defecto del servidor (5)
    ("search_events", ALL_SCOPES, {"limit": 6}, False, "limit como máximo 5"),
    ("search_events", ALL_SCOPES, {"limit": "3"}, False, "limit como máximo 5"),
    ("search_events", ALL_SCOPES, {"limit": True}, False, "limit como máximo 5"),
    ("list_my_orders", ALL_SCOPES, {"limit": 10}, True, ""),
    ("list_my_orders", ALL_SCOPES, {"limit": 11}, False, "limit como máximo 10"),
    ("request_refund", ALL_SCOPES, {"order_id": "ord_1", "reason": "No pude ir"}, True, ""),
    ("request_refund", ALL_SCOPES, {"order_id": "ord_1", "reason": ""}, False, "vacío"),
    ("request_refund", ALL_SCOPES, {"order_id": "ord_1"}, False, "vacío"),
    ("request_refund", ["catalog:read", "orders:read"], {"reason": "x"}, False, "refunds:write"),
    # Sin scopes en el token (Identity Platform): el resto de reglas se aplica igual.
    ("request_refund", None, {"order_id": "ord_1", "reason": "x"}, True, ""),
    ("request_refund", None, {"order_id": "ord_1", "reason": ""}, False, "vacío"),
    ("delete_account", ALL_SCOPES, {}, False, "no permitida"),
    ("get_partner_points", [], {}, True, ""),  # Sin scope: lo protege el consentimiento.
]


@pytest.fixture(scope="module")
def policies() -> PolicySet:
    return load_policies()


@pytest.mark.parametrize(("tool", "scopes", "arguments", "allowed", "reason"), CASES)
def test_common_semantics(
    policies: PolicySet,
    tool: str,
    scopes: list[str] | None,
    arguments: dict[str, Any],
    allowed: bool,
    reason: str,
) -> None:
    decision = policies.evaluate(tool, scopes, arguments)

    assert decision.allowed is allowed
    assert reason in decision.reason


def test_policy_lists_every_contract_tool_and_nothing_else(policies: PolicySet) -> None:
    # Una tool olvidada en la política quedaría denegada en los cuatro gateways.
    servers = [*SERVER_SCOPES, PARTNER]
    expected = {tool for server in servers for tool in contract_tools(server)}

    assert set(policies.tools) == expected


def test_generated_terraform_files_are_up_to_date(policies: PolicySet) -> None:
    stale = [
        path.name
        for path, content in generated_files(policies).items()
        if not path.exists() or path.read_text(encoding="utf-8") != content
    ]

    assert not stale, "Ejecuta: uv run python -m genaipocs_mcp.policies --update"


def _write(tmp_path: Path, servers: dict[str, Any]) -> Path:
    path = tmp_path / "policies.json"
    path.write_text(json.dumps({"version": 1, "servers": servers}), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("servers", "message"),
    [
        ({"payments": {}}, "Servidor desconocido"),
        ({"catalog": {"delete_event": {}}}, "no está en el contrato"),
        ({"catalog": {"search_events": {"arguments": {"page": {"max": 2}}}}}, "esquema"),
        # `max` sobre texto y `non_empty` sobre un entero no tienen sentido.
        ({"catalog": {"get_event": {"arguments": {"event_id": {"max": 2}}}}}, "no admitida"),
        (
            {"catalog": {"search_events": {"arguments": {"limit": {"non_empty": True}}}}},
            "no admitida",
        ),
    ],
)
def test_invalid_policies_fail_on_load(
    tmp_path: Path, servers: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        load_policies(_write(tmp_path, servers), CONTRACTS_DIR)


def test_cedar_one_permit_per_tool_scoped_to_the_gateway(policies: PolicySet) -> None:
    cedar = cedar_policies(policies)

    assert set(cedar) == {f"{p.server}_{p.tool}" for p in policies.tools.values()}
    assert all(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,47}", name) for name in cedar)
    for name, statement in cedar.items():
        server, tool = name.split("_", 1)
        assert statement.count("(") == statement.count(")")
        assert statement.rstrip().endswith(";")
        assert f'AgentCore::Action::"{server}___{tool}"' in statement
        assert f'AgentCore::Gateway::"{GATEWAY_ARN}"' in statement
        if server == PARTNER:  # Sin scope: lo protege el consentimiento del cliente (6.P3).
            assert "principal.getTag" not in statement and "when" not in statement
            continue
        assert f'principal.getTag("scope") like "* {SERVER_SCOPES[server][0]} *"' in statement


def test_cedar_argument_rules(policies: PolicySet) -> None:
    cedar = cedar_policies(policies)

    assert (
        "(!(context.input has limit) || context.input.limit <= 5)" in cedar["catalog_search_events"]
    )
    assert (
        'context.input has reason && context.input.reason != ""' in cedar["refunds_request_refund"]
    )
    assert "context.input" not in cedar["catalog_get_event"]


@pytest.mark.parametrize("server", sorted(SERVER_SCOPES))
def test_apim_fragment_is_well_formed_and_denies_by_default(
    policies: PolicySet, server: str
) -> None:
    fragment = apim_fragments(policies)[server]
    root = ElementTree.fromstring(f"<inbound>{fragment}</inbound>")
    expression = root.find("./choose/when/set-variable").get("value")  # type: ignore[union-attr]

    assert expression is not None
    for tool in contract_tools(server):
        assert f'case "{tool}":' in expression
    assert 'return "tool no permitida por la política: " + name;' in expression
    assert root.find(".//return-response/set-status").get("code") == "403"  # type: ignore[union-attr]


def _expression(fragment: str) -> str:
    root = ElementTree.fromstring(f"<inbound>{fragment}</inbound>")
    node = root.find("./choose/when/set-variable")
    assert node is not None
    return node.get("value", "")


def test_apim_csharp_rules(policies: PolicySet) -> None:
    # Se comprueba la expresión ya des-escapada: es lo que compila APIM.
    fragments = apim_fragments(policies)

    assert '(long)args["limit"] > 5)' in _expression(fragments["catalog"])
    assert '(long)args["limit"] > 10)' in _expression(fragments["ticketing"])
    assert '(string)args["reason"] == "")' in _expression(fragments["refunds"])


def test_apigee_extracts_only_ruled_arguments_and_denies_with_a_condition(
    policies: PolicySet,
) -> None:
    files = bundle_files(
        "refunds",
        tools=contract_tools("refunds"),
        issuer="sa@genaipocs-dev.iam.gserviceaccount.com",
        jwks_uri="https://www.googleapis.com/service_accounts/v1/metadata/jwk/sa",
        audience="api://genaipocs-mcp/refunds",
        scope="refunds:write",
        policy=apigee_policy(policies, "refunds", TOOL_VARIABLE),
    )
    for content in files.values():
        ElementTree.fromstring(content)
    flow = files["apiproxy/proxies/default.xml"]
    extract = files[f"apiproxy/policies/{APIGEE_EXTRACT}.xml"]

    steps = re.findall(r"<Name>([^<]+)</Name>", flow)
    assert (
        steps.index(APIGEE_EXTRACT)
        < steps.index(APIGEE_DENY)
        < steps.index("SpikeArrest-PerCustomer")
    )
    assert "$.params.arguments.reason" in extract
    assert '!(mcparg.request_refund_reason ~~ ".+")' in flow


def test_apigee_without_rules_adds_nothing(policies: PolicySet) -> None:
    empty = PolicySet({t: p for t, p in policies.tools.items() if not p.rules})

    assert apigee_policy(empty, "catalog", TOOL_VARIABLE).extract is None
