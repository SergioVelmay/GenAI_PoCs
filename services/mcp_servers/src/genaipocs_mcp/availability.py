"""Servidor caído detrás del gateway MCP: que se note (15.4).

FastMCP sigue sirviendo las tools de los servidores que responden (`provider_error_strategy="warn"`)
y así se queda: un servidor caído no tumba a los demás. Pero lo hace en silencio. Medido en Cloud
Run el 27-12-2026, `tools/list` respondía 200 sin las tools que faltaban, y llamar a una de ellas
daba "Unknown tool", como si no existiera. Aquí se corrigen las dos cosas:

- `MonitoredProxy` escribe una línea estable por servidor, para poner una alerta en cada nube:
  `mcp_server_unavailable server=catalog operation=list_tools error=ConnectError`. Con el tipo de la
  excepción y no con su texto, que puede llevar URLs internas.
- `AvailabilityMiddleware` responde con el mismo error tipado que los servidores: `unavailable`,
  reintentable solo en lecturas (una escritura cortada a medias pudo llegar a hacerse).

Además, llamar a una tool solo contacta con su servidor (14 B.8b). FastMCP la busca en todos los
proveedores, así que con la caché vacía una consulta de pedidos despertaba también a catálogo y a
reembolsos, pedía un token para cada uno y esperaba al más lento. La política ya dice de quién es.

La lista incompleta no lleva aviso para el cliente: `on_list_tools` solo devuelve las tools, y
añadir `_meta` a la respuesta obligaría a tocar el interior de FastMCP.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from contextvars import ContextVar
from typing import Any

import mcp_types as mt
from fastmcp.exceptions import NotFoundError
from fastmcp.exceptions import ToolError as FastMCPToolError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.server.providers.proxy import ProxyProvider
from fastmcp.tools.base import Tool as MCPTool
from fastmcp.tools.base import ToolResult
from fastmcp.utilities.versions import VersionSpec
from mcp.shared.exceptions import MCPError

from genaipocs_core.application.tools import ToolError, ToolExecutor
from genaipocs_core.ports import ToolCall
from genaipocs_mcp.policies import PolicySet, ToolPolicy

logger = logging.getLogger(__name__)

# Con estos códigos el servidor ha contestado: la petición está mal, no el servidor.
_ANSWERED = frozenset({mt.INVALID_REQUEST, mt.INVALID_PARAMS, mt.METHOD_NOT_FOUND})

# Servidores que no se han podido listar en la petición en curso. Es un conjunto mutable porque
# FastMCP lista los servidores en tareas aparte, que copian el contexto pero comparten el objeto.
_failed: ContextVar[set[str] | None] = ContextVar("mcp_failed_servers", default=None)


def _is_outage(error: BaseException | None) -> bool:
    if isinstance(error, ToolError):
        return error.kind != "unauthenticated"  # Culpa de la petición, no del servidor.
    if isinstance(error, MCPError):
        return error.error.code not in _ANSWERED
    return error is not None


def _report(server: str, operation: str, error: BaseException) -> None:
    # `ProxyProvider` envuelve el error de red: el tipo útil es el de la causa.
    root = error
    while root.__cause__ is not None:
        root = root.__cause__
    logger.warning(
        "mcp_server_unavailable server=%s operation=%s error=%s",
        server,
        operation,
        type(root).__name__,
    )


class MonitoredProxy(ProxyProvider):
    """`ProxyProvider` que avisa cuando su servidor no se puede listar y que no lo contacta por
    una tool que la política asigna a otro."""

    def __init__(self, server: str, client_factory: Any, policies: PolicySet | None = None) -> None:
        super().__init__(client_factory)
        self._server = server
        tools = policies.tools.values() if policies is not None else ()
        self._foreign_tools = frozenset(p.tool for p in tools if p.server != server)

    async def _get_tool(self, name: str, version: VersionSpec | None = None) -> MCPTool | None:
        if name in self._foreign_tools:
            return None
        return await super()._get_tool(name, version)

    async def _list_tools(self) -> Sequence[MCPTool]:
        try:
            return await super()._list_tools()
        except Exception as exc:
            if _is_outage(exc):
                _report(self._server, "list_tools", exc)
                failed = _failed.get()
                if failed is not None:
                    failed.add(self._server)
            raise


class AvailabilityMiddleware(Middleware):
    """Va la última: la política y la auditoría ven el resultado ya traducido."""

    def __init__(self, policies: PolicySet, servers: Sequence[str]) -> None:
        # La política dice de qué servidor es cada tool aunque no se haya podido listar.
        self._tools = {name: p for name, p in policies.tools.items() if p.server in servers}

    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        policy = self._tools.get(context.message.name)
        if policy is None:
            return await call_next(context)
        failed: set[str] = set()
        token = _failed.set(failed)
        try:
            return await call_next(context)
        except NotFoundError:
            if policy.server not in failed:
                raise  # El servidor responde y no tiene esa tool.
            return _unavailable(policy)
        except FastMCPToolError as exc:
            # Un error de la propia tool llega como resultado, no como excepción: si hay causa, es
            # que no se pudo hablar con el servidor (la tool estaba en la caché de la lista).
            cause = exc.__cause__
            if cause is None or not _is_outage(cause):
                raise
            _report(policy.server, "call_tool", cause)
            return _unavailable(policy)
        finally:
            _failed.reset(token)


def _unavailable(policy: ToolPolicy) -> ToolResult:
    execution = ToolExecutor.failure(
        ToolCall(id="mcp", name=policy.tool, arguments="{}"),
        "unavailable",
        f"El servicio '{policy.server}' no está disponible ahora.",
        0.0,
        retryable=policy.read_only,
    )
    return ToolResult(
        content=execution.output, structured_content=json.loads(execution.output), is_error=True
    )
