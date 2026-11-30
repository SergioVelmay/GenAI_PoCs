"""Carril A (AWS): agente definido por configuración en el AgentCore harness (pasada 7.P3).

El sustituto de Bedrock Agents (clásico, en modo mantenimiento desde el 30-07-2026) y el
equivalente de Foundry Agent Service: se declaran modelo, prompt y tools, y AWS ejecuta el
bucle. Las tools son *inline functions*: el harness se detiene (`stopReason = "tool_use"`),
devuelve la llamada al cliente y espera el `toolResult` en la misma sesión. Así la identidad y
las escrituras nunca salen del backend (nuestro `JournaledExecutor`), como en `foundry`.

- **Historial en la sesión** (`runtimeSessionId`): cada invocación manda solo lo nuevo (el
  mensaje del cliente o los resultados de las tools).
- **Mínimo privilegio**: sin `allowedTools`, el harness ofrece al modelo sus tools integradas
  (`shell`, lectura y escritura de ficheros...). La definición solo permite nuestras tools.
- **Sin rol `developer`**: los mensajes son `user`/`assistant`. El contexto de sesión viaja como
  segundo bloque de `systemPrompt` en cada invocación (el primero, el prompt estable, conserva
  la caché de prefijo).
- **Memoria del harness desactivada**: las preferencias son nuestras (`PreferenceStore`).

`LocalHarness` emula el servicio con la misma definición y el `LLMPort` (y genera el mismo
*stream* de eventos que se analiza con `parse_stream`); `BotoHarnessClient` es el cliente real.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from genaipocs_core.application.tools import ToolRegistry
from genaipocs_core.application.tools.loop import ToolExecution
from genaipocs_core.ports import ChatMessage, LLMPort, LLMResponse, Role, TokenUsage, ToolCall
from genaipocs_core.ports.llm import ToolConfig, ToolSpec

if TYPE_CHECKING:
    from mypy_boto3_bedrock_agentcore import BedrockAgentCoreClient

type Message = dict[str, Any]
type Event = Mapping[str, Any]

HARNESS_NAME = "genaipocs_booking_agent"  # [a-zA-Z][a-zA-Z0-9_]{0,39}
TOOL_USE = "tool_use"
END_TURN = "end_turn"
_ERRORS = ("validationException", "internalServerException", "runtimeClientError")


class HarnessError(RuntimeError):
    """Error del harness dentro del *stream* o una reanudación inválida de la sesión."""


@dataclass(frozen=True, slots=True)
class HarnessReply:
    text: str
    # Llamadas a *inline functions* pendientes (solo con `stop_reason == "tool_use"`).
    calls: tuple[ToolCall, ...]
    stop_reason: str
    usage: TokenUsage | None = None


class HarnessClient(Protocol):
    async def invoke(
        self, *, session_id: str, actor_id: str, messages: Sequence[Message], system: Sequence[str]
    ) -> HarnessReply: ...


# ---------- Definición (la misma para el emulador, CreateHarness y Terraform) ----------


def inline_function(spec: ToolSpec) -> dict[str, Any]:
    return {
        "type": "inline_function",
        "name": spec.name,
        "config": {
            "inlineFunction": {
                "description": spec.description,
                "inputSchema": dict(spec.json_schema),
            }
        },
    }


def harness_definition(
    system_prompt: str, tools: ToolRegistry, *, model_id: str, max_iterations: int
) -> dict[str, Any]:
    """Parámetros de `CreateHarness` (sin `executionRoleArn`, que pone Terraform)."""
    specs = [tool.spec() for tool in tools]
    return {
        "harnessName": HARNESS_NAME,
        "model": {"bedrockModelConfig": {"modelId": model_id}},
        "systemPrompt": [{"text": system_prompt}],
        "tools": [inline_function(spec) for spec in specs],
        # Solo nuestras tools: `"@nombre"` selecciona una tool configurada; sin la lista, el
        # modelo tendría las integradas (`shell`, ficheros...) en una microVM con nuestro rol.
        "allowedTools": [f"@{spec.name}" for spec in specs],
        "memory": {"disabled": {}},
        # Cada llamada a una inline function devuelve el control: el límite real es nuestro.
        "maxIterations": max_iterations,
    }


def user_text(text: str) -> Message:
    return {"role": "user", "content": [{"text": text}]}


def tool_results(executions: Iterable[ToolExecution]) -> Message:
    """Todos los resultados de una ronda en un solo mensaje, en el orden de las llamadas."""
    return {
        "role": "user",
        "content": [
            {
                "toolResult": {
                    "toolUseId": e.call.id,
                    "content": [{"text": e.output}],
                    "status": "error" if e.is_error else "success",
                }
            }
            for e in executions
        ],
    }


# ---------- Stream de InvokeHarness ----------


def parse_stream(events: Iterable[Event], inline: frozenset[str]) -> HarnessReply:
    """Texto y llamadas inline del **último** mensaje del asistente, motivo de parada y uso.

    Los bloques `toolUse` de tools que ejecuta el propio harness (MCP, Gateway...) no son
    nuestros: solo cuentan los de `inline` y solo si el turno se detiene en `tool_use`.
    """
    text: list[str] = []
    uses: dict[int, tuple[str, str]] = {}
    inputs: dict[int, list[str]] = {}
    stop_reason, usage = "", None
    for event in events:
        if error := next((event[k] for k in _ERRORS if k in event), None):
            raise HarnessError(error.get("message", "Error del harness."))
        if "messageStart" in event:
            text, uses, inputs = [], {}, {}
        elif start := event.get("contentBlockStart"):
            tool_use = start.get("start", {}).get("toolUse")
            if tool_use and tool_use.get("name") in inline:
                uses[start["contentBlockIndex"]] = (tool_use["toolUseId"], tool_use["name"])
        elif delta_event := event.get("contentBlockDelta"):
            delta, index = delta_event.get("delta", {}), delta_event.get("contentBlockIndex")
            if "text" in delta:
                text.append(delta["text"])
            elif "toolUse" in delta and index in uses:
                inputs.setdefault(index, []).append(delta["toolUse"].get("input", ""))
        elif "messageStop" in event:
            stop_reason = event["messageStop"].get("stopReason", "")
        elif (metadata := event.get("metadata")) and (raw := metadata.get("usage")):
            usage = TokenUsage(
                raw.get("inputTokens", 0),
                raw.get("outputTokens", 0),
                cached_input_tokens=raw.get("cacheReadInputTokens", 0),
            )
    calls = tuple(
        ToolCall(use_id, name, "".join(inputs.get(index, [])) or "{}")
        for index, (use_id, name) in sorted(uses.items())
    )
    return HarnessReply("".join(text), calls if stop_reason == TOOL_USE else (), stop_reason, usage)


def response_events(response: LLMResponse) -> list[Event]:
    """El *stream* que emitiría el harness para una respuesta del modelo (para el emulador)."""
    events: list[Event] = [{"messageStart": {"role": "assistant"}}]
    index = 0
    if response.content:
        events.append(
            {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": response.content}}}
        )
        events.append({"contentBlockStop": {"contentBlockIndex": 0}})
        index = 1
    for offset, call in enumerate(response.tool_calls, start=index):
        tool_use = {"toolUseId": call.id, "name": call.name, "type": "inline_function"}
        events.append(
            {"contentBlockStart": {"contentBlockIndex": offset, "start": {"toolUse": tool_use}}}
        )
        events.append(
            {
                "contentBlockDelta": {
                    "contentBlockIndex": offset,
                    "delta": {"toolUse": {"input": call.arguments}},
                }
            }
        )
        events.append({"contentBlockStop": {"contentBlockIndex": offset}})
    stop = TOOL_USE if response.tool_calls else END_TURN
    events.append({"messageStop": {"stopReason": stop}})
    if (usage := response.usage) is not None:
        events.append(
            {
                "metadata": {
                    "usage": {
                        "inputTokens": usage.input_tokens,
                        "outputTokens": usage.output_tokens,
                        "totalTokens": usage.input_tokens + usage.output_tokens,
                        "cacheReadInputTokens": usage.cached_input_tokens,
                    }
                }
            }
        )
    return events


# ---------- Emulador local y cliente real ----------


class LocalHarness:
    """Emulador: sesiones en memoria + definición del harness + `LLMPort`.

    Reproduce la regla de reanudación documentada: con una llamada inline pendiente, la sesión
    solo acepta los `toolResult` de esas llamadas (ni texto nuevo ni resultados de otras).
    """

    def __init__(self, llm: LLMPort, definition: Mapping[str, Any]) -> None:
        self._llm = llm
        allowed = {name.removeprefix("@") for name in definition["allowedTools"]}
        specs = tuple(
            ToolSpec(
                t["name"],
                t["config"]["inlineFunction"]["description"],
                t["config"]["inlineFunction"]["inputSchema"],
            )
            for t in definition["tools"]
            if t["type"] == "inline_function" and t["name"] in allowed
        )
        self._tools = ToolConfig(specs) if specs else None
        self.inline = frozenset(spec.name for spec in specs)
        self.sessions: dict[str, list[ChatMessage]] = {}
        self.pending: dict[str, set[str]] = {}

    def _append(self, session_id: str, messages: Sequence[Message]) -> None:
        history = self.sessions.setdefault(session_id, [])
        blocks = [block for message in messages for block in message["content"]]
        results = [b["toolResult"] for b in blocks if "toolResult" in b]
        texts = [b["text"] for b in blocks if "text" in b]
        pending = self.pending.get(session_id, set())
        if pending and ({r["toolUseId"] for r in results} != pending or texts):
            raise HarnessError("La sesión espera los toolResult de sus llamadas pendientes.")
        if results and not pending:
            raise HarnessError("toolResult sin llamada pendiente en la sesión.")
        for result in results:
            output = "".join(part.get("text", "") for part in result["content"])
            history.append(
                ChatMessage(
                    Role.TOOL,
                    output,
                    tool_call_id=result["toolUseId"],
                    is_error=result.get("status") == "error",
                )
            )
        if texts:
            history.append(ChatMessage(Role.USER, "\n\n".join(texts)))

    async def invoke(
        self, *, session_id: str, actor_id: str, messages: Sequence[Message], system: Sequence[str]
    ) -> HarnessReply:
        self._append(session_id, messages)
        history = self.sessions[session_id]
        prompt = [
            ChatMessage(Role.SYSTEM, system[0], cache_checkpoint=True),
            *(ChatMessage(Role.SYSTEM, block) for block in system[1:]),
            *history,
        ]
        response = await self._llm.complete(prompt, tools=self._tools)
        history.append(
            ChatMessage(Role.ASSISTANT, response.content, tool_calls=response.tool_calls)
        )
        self.pending[session_id] = {call.id for call in response.tool_calls}
        return parse_stream(response_events(response), self.inline)


class BotoHarnessClient:
    """Cliente real: `bedrock-agentcore` `InvokeHarness` (síncrono, en un hilo)."""

    def __init__(
        self, client: BedrockAgentCoreClient, harness_arn: str, inline: Iterable[str]
    ) -> None:
        self._client = client
        self._harness_arn = harness_arn
        self._inline = frozenset(inline)

    async def invoke(
        self, *, session_id: str, actor_id: str, messages: Sequence[Message], system: Sequence[str]
    ) -> HarnessReply:
        def call() -> list[Event]:
            response = self._client.invoke_harness(
                harnessArn=self._harness_arn,
                runtimeSessionId=session_id,
                actorId=actor_id,
                messages=list(messages),  # type: ignore[arg-type]
                systemPrompt=[{"text": block} for block in system],
            )
            # Consumir el EventStream es bloqueante: se hace aquí, dentro del hilo.
            return [dict(event) for event in response["stream"]]

        return parse_stream(await asyncio.to_thread(call), self._inline)
