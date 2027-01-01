"""Política por tool y por argumento de los gateways MCP (pasada 6.P2).

Una sola fuente, `contracts/policies.json`, y cuatro formas de aplicarla:

| Dónde | Cómo | Generado por |
|---|---|---|
| Gateway propio (carril B) | `PolicyMiddleware` en `on_call_tool` | `PolicySet.evaluate` |
| AgentCore Gateway (AWS) | AgentCore Policy: un `permit` de Cedar por tool | `cedar_policies` |
| API Management (Azure) | Expresión C# sobre el JSON-RPC, antes de reenviar | `apim_fragments` |
| Apigee (GCP) | `ExtractVariables` + `RaiseFault` con condición | `apigee_policy` |

Semántica común (deny por defecto, como Cedar):

1. Una tool que no está en la política se deniega.
2. Cada tool exige el scope de su servidor (`SERVER_SCOPES`) en el token de entrada (la del
   partner, 6.P3, ninguno: la protege el consentimiento del cliente). En APIM y
   Apigee lo cubre ya el token del propio servidor (`validate-jwt` / `VerifyJWT`).
3. Reglas de argumento: `max` (entero; si el argumento viene, como máximo N: si no viene, el
   servidor aplica su valor por defecto, que está por debajo) y `non_empty` (texto obligatorio y no
   vacío).

Es **defensa en profundidad**, no negocio: el gateway solo ve lo que llega en la llamada
(argumentos, scopes, claims). Las reglas que necesitan datos (importe del pedido, plazo del
evento) las decide el dominio (regla 6).

    uv run python -m genaipocs_mcp.policies            # comprueba que lo generado está al día
    uv run python -m genaipocs_mcp.policies --update   # regenera Terraform de AWS y Azure
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape, quoteattr

import mcp_types as mt
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools.base import ToolResult

from genaipocs_mcp.auth import SERVER_SCOPES
from genaipocs_mcp.contracts import CONTRACTS_DIR
from genaipocs_mcp.third_party import PROVIDER as PARTNER

logger = logging.getLogger(__name__)

POLICY_FILE = CONTRACTS_DIR / "policies.json"
REPO_ROOT = CONTRACTS_DIR.parents[2]
AWS_GENERATED = REPO_ROOT / "infra/terraform/aws/generated/mcp_policies.json"
AZURE_GENERATED = REPO_ROOT / "infra/terraform/azure/generated/mcp_tool_policies.json"
# Terraform lo sustituye por el ARN del gateway (Cedar exige el recurso concreto por acción).
GATEWAY_ARN = "{gateway_arn}"
_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
# Servidores MCP y, en el gateway, la tool del partner (OAuth saliente, sin scope propio).
_SCOPES: dict[str, list[str]] = {**SERVER_SCOPES, PARTNER: []}


@dataclass(frozen=True, slots=True)
class ArgumentRule:
    argument: str
    max: int | None = None
    non_empty: bool = False

    def describe(self) -> str:
        if self.max is not None:
            return f"{self.argument} como máximo {self.max}"
        return f"{self.argument} no puede estar vacío"

    def violated(self, arguments: Mapping[str, Any]) -> bool:
        if self.max is not None:
            if self.argument not in arguments:
                return False
            value = arguments[self.argument]
            # `bool` es un `int` en Python; en JSON (y en Cedar) no.
            return isinstance(value, bool) or not isinstance(value, int) or value > self.max
        value = arguments.get(self.argument)
        return not isinstance(value, str) or value == ""


@dataclass(frozen=True, slots=True)
class ToolPolicy:
    server: str
    tool: str
    scopes: tuple[str, ...]
    rules: tuple[ArgumentRule, ...] = ()
    # Anotación `readOnlyHint` del contrato; sin ella se asume escritura.
    read_only: bool = False


@dataclass(frozen=True, slots=True)
class Decision:
    allowed: bool
    reason: str = ""


@dataclass(frozen=True, slots=True)
class PolicySet:
    tools: Mapping[str, ToolPolicy]

    def evaluate(
        self, tool: str, scopes: Collection[str] | None, arguments: Mapping[str, Any]
    ) -> Decision:
        """`scopes=None`: el token de entrada no trae scopes (Identity Platform, 6.G2) y el
        gateway decide él cuál recibe cada servidor; se aplican el resto de reglas."""
        policy = self.tools.get(tool)
        if policy is None:
            return Decision(False, f"tool no permitida por la política: {tool}")
        missing = [scope for scope in policy.scopes if scopes is not None and scope not in scopes]
        if missing:
            return Decision(False, f"{tool}: falta el scope {', '.join(missing)}")
        for rule in policy.rules:
            if rule.violated(arguments):
                return Decision(False, f"{tool}: {rule.describe()}")
        return Decision(True)

    def for_server(self, server: str) -> list[ToolPolicy]:
        return sorted((p for p in self.tools.values() if p.server == server), key=lambda p: p.tool)


def _contract_tools(server: str, contracts_dir: Path) -> dict[str, dict[str, Any]]:
    contract: dict[str, Any] = json.loads(
        (contracts_dir / f"{server}.json").read_text(encoding="utf-8")
    )
    return {tool["name"]: tool for tool in contract["tools"]}


def _argument_type(schema: Mapping[str, Any]) -> set[str]:
    if "type" in schema:
        return {str(schema["type"])}
    return {str(option.get("type")) for option in schema.get("anyOf", [])}


def load_policies(path: Path = POLICY_FILE, contracts_dir: Path = CONTRACTS_DIR) -> PolicySet:
    """Carga y valida la política contra los contratos: tools y argumentos deben existir."""
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    tools: dict[str, ToolPolicy] = {}
    for server, server_tools in data["servers"].items():
        if server not in _SCOPES:
            raise ValueError(f"Servidor desconocido en la política: {server}")
        contract = _contract_tools(server, contracts_dir)
        for tool, spec in server_tools.items():
            if tool not in contract:
                raise ValueError(f"{server}.{tool} no está en el contrato del servidor")
            if tool in tools:
                raise ValueError(f"Tool repetida en la política: {tool}")
            properties = contract[tool]["inputSchema"].get("properties", {})
            rules = []
            for argument, rule in sorted(spec.get("arguments", {}).items()):
                if argument not in properties or not _NAME.fullmatch(argument):
                    raise ValueError(f"{tool}.{argument} no está en el esquema de la tool")
                kinds = _argument_type(properties[argument])
                if set(rule) == {"max"} and isinstance(rule["max"], int) and "integer" in kinds:
                    rules.append(ArgumentRule(argument, max=rule["max"]))
                elif rule == {"non_empty": True} and "string" in kinds:
                    rules.append(ArgumentRule(argument, non_empty=True))
                else:
                    raise ValueError(f"Regla no admitida para {tool}.{argument}: {rule}")
            tools[tool] = ToolPolicy(
                server,
                tool,
                tuple(_SCOPES[server]),
                tuple(rules),
                read_only=bool(contract[tool].get("annotations", {}).get("readOnlyHint")),
            )
    return PolicySet(tools)


# ---------- AWS: AgentCore Policy (Cedar) ----------


def _cedar_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)  # Mismo escapado que Cedar (comillas, barras).


def _cedar_scope(scope: str) -> str:
    # `scope` es una lista separada por espacios: igualdad o palabra completa, no subcadena
    # (`like "*refunds:write*"` aceptaría también `refunds:writeall`).
    tag = 'principal.getTag("scope")'
    options = [
        f"{tag} == {_cedar_string(scope)}",
        f"{tag} like {_cedar_string(scope + ' *')}",
        f"{tag} like {_cedar_string('* ' + scope)}",
        f"{tag} like {_cedar_string('* ' + scope + ' *')}",
    ]
    return "(" + " ||\n     ".join(options) + ")"


def _cedar_rule(rule: ArgumentRule) -> str:
    arg = f"context.input.{rule.argument}"
    if rule.max is not None:
        return f"(!(context.input has {rule.argument}) || {arg} <= {rule.max})"
    return f'context.input has {rule.argument} && {arg} != ""'


def cedar_policies(policies: PolicySet) -> dict[str, str]:
    """Un `permit` por tool (nombre de política → Cedar). Lo que no se permite, se deniega."""
    result = {}
    for policy in sorted(policies.tools.values(), key=lambda p: (p.server, p.tool)):
        conditions = ['principal.hasTag("scope")'] if policy.scopes else []
        conditions += [_cedar_scope(scope) for scope in policy.scopes]
        conditions += [_cedar_rule(rule) for rule in policy.rules]
        when = "\nwhen {\n  " + " &&\n  ".join(conditions) + "\n}" if conditions else ""
        # Acción de un target MCP: <target>___<tool>; el target se llama como el servidor.
        action = f"{policy.server}___{policy.tool}"
        result[f"{policy.server}_{policy.tool}"] = (
            "// Generado por genaipocs_mcp.policies desde contracts/policies.json.\n"
            "permit (\n"
            "  principal is AgentCore::OAuthUser,\n"
            f"  action == AgentCore::Action::{_cedar_string(action)},\n"
            f"  resource == AgentCore::Gateway::{_cedar_string(GATEWAY_ARN)}\n"
            ")" + when + ";\n"
        )
    return result


# ---------- Azure: API Management (expresión C#) ----------


def _csharp_check(rule: ArgumentRule) -> str:
    arg = f'args["{rule.argument}"]'
    if rule.max is not None:
        return (
            f"if ({arg} != null && ({arg}.Type != JTokenType.Integer || (long){arg} > {rule.max}))"
        )
    return f'if ({arg} == null || {arg}.Type != JTokenType.String || (string){arg} == "")'


def _csharp_denial(server_policies: list[ToolPolicy]) -> str:
    lines = [
        "@{",
        "    var body = context.Request.Body.As<JObject>(preserveContent: true);",
        '    if (body == null || (string)body["method"] != "tools/call") { return ""; }',
        '    var name = (string)body["params"]?["name"];',
        '    var args = body["params"]?["arguments"] as JObject ?? new JObject();',
        "    switch (name) {",
    ]
    for policy in server_policies:
        lines.append(f'        case "{policy.tool}":')
        for rule in policy.rules:
            reason = json.dumps(f"{policy.tool}: {rule.describe()}", ensure_ascii=False)
            lines.append(f"            {_csharp_check(rule)} {{ return {reason}; }}")
        lines.append('            return "";')
    lines += [
        "        default:",
        '            return "tool no permitida por la política: " + name;',
        "    }",
        "}",
    ]
    return "\n".join(lines)


_APIM_ERROR_BODY = """@{
    var body = context.Request.Body.As<JObject>(preserveContent: true);
    return new JObject(
        new JProperty("jsonrpc", "2.0"),
        new JProperty("id", body?["id"]),
        new JProperty("error", new JObject(
            new JProperty("code", -32001),
            new JProperty("message", "Denegado por la política del gateway: "
                + (string)context.Variables["mcpPolicyDenied"])))).ToString();
}"""


def apim_fragments(policies: PolicySet) -> dict[str, str]:
    """Fragmento de `<inbound>` por servidor: deniega con 403 y error JSON-RPC antes del backend."""
    result = {}
    for server in SERVER_SCOPES:
        denial = _csharp_denial(policies.for_server(server))
        is_post = '@(context.Request.Method == "POST")'
        denied = '@(((string)context.Variables["mcpPolicyDenied"]).Length > 0)'
        result[
            server
        ] = f"""<!-- Generado por genaipocs_mcp.policies desde contracts/policies.json. -->
<choose>
  <when condition={quoteattr(is_post)}>
    <set-variable name="mcpPolicyDenied" value={quoteattr(denial)} />
    <choose>
      <when condition={quoteattr(denied)}>
        <return-response>
          <set-status code="403" reason="Forbidden" />
          <set-header name="Content-Type" exists-action="override">
            <value>application/json</value>
          </set-header>
          <set-body>{escape(_APIM_ERROR_BODY)}</set-body>
        </return-response>
      </when>
    </choose>
  </when>
</choose>"""
    return result


# ---------- GCP: Apigee (ExtractVariables + condición) ----------

APIGEE_EXTRACT = "ExtractVariables-ToolArguments"
APIGEE_DENY = "RaiseFault-PolicyDenied"
_APIGEE_PREFIX = "mcparg"


@dataclass(frozen=True, slots=True)
class ApigeePolicy:
    """Piezas del bundle de un servidor; `extract` es `None` si no hay reglas de argumento."""

    extract: str | None
    deny_condition: str | None


def apigee_policy(policies: PolicySet, server: str, tool_variable: str) -> ApigeePolicy:
    """`tool_variable`: la variable de `ParsePayload` con el nombre de la tool."""
    variables = []
    clauses = []
    for policy in policies.for_server(server):
        for rule in policy.rules:
            name = f"{policy.tool}_{rule.argument}"
            var = f"{_APIGEE_PREFIX}.{name}"
            variables.append(
                f'    <Variable name="{name}">\n'
                f"      <JSONPath>$.params.arguments.{rule.argument}</JSONPath>\n"
                "    </Variable>"
            )
            if rule.max is not None:
                # Sin el argumento, la variable no existe y `~~` es falso: vale el defecto.
                broken = f'({var} ~~ ".+") and !({var} <= {rule.max})'
            else:
                broken = f'!({var} ~~ ".+")'
            clauses.append(f'({tool_variable} = "{policy.tool}" and {broken})')
    if not clauses:
        return ApigeePolicy(None, None)
    extract = (
        f'<ExtractVariables name="{APIGEE_EXTRACT}">\n'
        f"  <VariablePrefix>{_APIGEE_PREFIX}</VariablePrefix>\n"
        "  <JSONPayload>\n" + "\n".join(variables) + "\n  </JSONPayload>\n"
        "  <IgnoreUnresolvedVariables>true</IgnoreUnresolvedVariables>\n"
        "  <Source>request</Source>\n"
        "</ExtractVariables>\n"
    )
    return ApigeePolicy(extract, " or ".join(clauses))


# ---------- Carril B: gateway propio ----------


class PolicyMiddleware(Middleware):
    """Aplica la política antes de reenviar `tools/call` al servidor.

    Ojo: no evita el token exchange. Para resolver la tool, `ProxyProvider` lista antes los tres
    servidores (y pide sus tokens); la política corta después, antes de la llamada en sí.
    """

    def __init__(self, policies: PolicySet, *, check_scopes: bool = True) -> None:
        self._policies = policies
        self._check_scopes = check_scopes

    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        token = get_access_token()
        scopes = (token.scopes if token is not None else []) if self._check_scopes else None
        decision = self._policies.evaluate(
            context.message.name, scopes, context.message.arguments or {}
        )
        if not decision.allowed:
            logger.warning(
                "mcp_policy_denied caller=%s %s",
                token.subject if token is not None else "anonymous",
                decision.reason,
            )
            # El mensaje llega al modelo como error de tool: puede corregir la llamada.
            raise ToolError(f"Denegado por la política del gateway: {decision.reason}")
        return await call_next(context)


# ---------- Ficheros generados para Terraform ----------


def generated_files(policies: PolicySet) -> dict[Path, str]:
    def render(data: Mapping[str, str]) -> str:
        return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"

    return {
        AWS_GENERATED: render(cedar_policies(policies)),
        AZURE_GENERATED: render(apim_fragments(policies)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Política de tools MCP (6.P2)")
    parser.add_argument("--update", action="store_true", help="Regenera los ficheros")
    args = parser.parse_args()
    stale = []
    for path, content in generated_files(load_policies()).items():
        if args.update:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8", newline="\n")
            print(f"actualizado {path.relative_to(REPO_ROOT).as_posix()}")
        elif not path.exists() or path.read_text(encoding="utf-8") != content:
            stale.append(path.relative_to(REPO_ROOT).as_posix())
    if stale:
        print(f"Desactualizados: {', '.join(stale)}. Ejecuta con --update.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
