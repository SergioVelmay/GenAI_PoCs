"""Adaptador Amazon Bedrock con la Converse API (misma forma para Claude, Nova, Llama...).

Prompt caching: explícito. Se inserta un bloque `cachePoint` al final del prefijo estable;
Bedrock informa de `cacheWriteInputTokens` (1.ª vez) y `cacheReadInputTokens` (siguientes).
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from collections.abc import AsyncGenerator, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Literal, Self, cast

import boto3
from botocore.config import Config
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    ReadTimeoutError,
)
from botocore.exceptions import ConnectionError as BotoConnectionError

from genaipocs_core.config import BedrockSettings
from genaipocs_core.ports import (
    ChatMessage,
    LLMError,
    LLMRateLimitError,
    LLMResponse,
    LLMStreamEvent,
    LLMTransientError,
    ResponseSchema,
    Role,
    TextDelta,
    TokenUsage,
    ToolCall,
    ToolConfig,
)

if TYPE_CHECKING:
    from mypy_boto3_bedrock_runtime import BedrockRuntimeClient
    from mypy_boto3_bedrock_runtime.type_defs import (
        ContentBlockTypeDef,
        ConverseRequestTypeDef,
        ConverseResponseTypeDef,
        InferenceConfigurationTypeDef,
        MessageTypeDef,
        SystemContentBlockTypeDef,
        ToolChoiceTypeDef,
        ToolConfigurationTypeDef,
    )

# "tool": tool use forzado (portable, funciona en Claude y Nova).
# "native": `outputConfig` con JSON Schema (más reciente; comprueba qué modelos lo soportan).
type StructuredMode = Literal["tool", "native"]

_END = object()  # Fin del stream de ConverseStream (lo pone el hilo lector).

# Claude 5 en Bedrock (13.4): rechazan `temperature` con un valor que no sea el predeterminado
# (400), así que no se envía; Haiku 5.5 trae el razonamiento activado y se apaga (lo admite con el
# esfuerzo por defecto), para que cueste y tarde como Haiku 4.5; y desde Sonnet y Opus 5.5 (y
# Fable 5.1) el tool use forzado da 400, así que la salida estructurada va por `outputConfig`.
CLAUDE_5 = re.compile(r"anthropic\.claude-(?:haiku|sonnet|opus|fable|mythos)-5")
_THINKING_OFF = re.compile(r"anthropic\.claude-haiku-5")
_NO_FORCED_TOOLS = re.compile(
    r"anthropic\.claude-(?:sonnet|opus)-5-[5-9]|anthropic\.claude-(?:fable|mythos)-5-[1-9]"
)

# Prompt caching en Bedrock (13.4): solo Claude y Nova lo admiten. Con otro modelo (gpt-oss, el
# juez del plan Free) un `cachePoint` da AccessDeniedException, así que no se envía.
_PROMPT_CACHE = re.compile(r"anthropic\.claude|amazon\.nova")

_TRANSIENT_CODES = frozenset(
    {
        "serviceunavailableexception",
        "internalserverexception",
        "modelnotreadyexception",
        "modeltimeoutexception",
        # Solo en streaming: el modelo falla a mitad de la respuesta.
        "modelstreamerrorexception",
    }
)


def _to_llm_error(exc: ClientError | BotoCoreError) -> LLMError:
    if isinstance(exc, ClientError):
        # En streaming los códigos llegan en camelCase (`throttlingException`): sin mayúsculas.
        code = exc.response.get("Error", {}).get("Code", "").lower()
        if code == "throttlingexception":
            return LLMRateLimitError(str(exc))
        if code in _TRANSIENT_CODES:
            return LLMTransientError(str(exc))
        return LLMError(str(exc))
    if isinstance(exc, BotoConnectionError | ConnectTimeoutError | ReadTimeoutError):
        return LLMTransientError(str(exc))
    return LLMError(str(exc))  # Credenciales, región... no se arreglan reintentando.


def _tool_input(arguments: str) -> dict[str, Any]:
    # Converse exige un objeto JSON; unos argumentos inválidos (p. ej. tras un fallback desde
    # Azure) viajan vacíos y el error de validación ya está en el toolResult siguiente.
    try:
        parsed = json.loads(arguments)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _content(message: ChatMessage, *, cache: bool = True) -> list[ContentBlockTypeDef]:
    content: list[ContentBlockTypeDef] = []
    if message.role is Role.TOOL:
        if message.tool_call_id is None:
            raise LLMError("Un mensaje TOOL necesita tool_call_id.")
        content.append(
            {
                "toolResult": {
                    "toolUseId": message.tool_call_id,
                    "content": [{"text": message.content}],
                    "status": "error" if message.is_error else "success",
                }
            }
        )
    elif message.content:  # Converse rechaza bloques de texto vacíos.
        content.append({"text": message.content})
    content.extend(
        {"toolUse": {"toolUseId": c.id, "name": c.name, "input": _tool_input(c.arguments)}}
        for c in message.tool_calls
    )
    if message.cache_checkpoint and cache:
        content.append({"cachePoint": {"type": "default"}})
    return content


def _tool_configuration(config: ToolConfig) -> ToolConfigurationTypeDef:
    choice: ToolChoiceTypeDef
    if config.choice == "auto":
        choice = {"auto": {}}
    elif config.choice == "required":
        choice = {"any": {}}
    else:
        choice = {"tool": {"name": config.choice}}
    return {
        "tools": [
            {
                "toolSpec": {
                    "name": spec.name,
                    "description": spec.description,
                    "inputSchema": {"json": dict(spec.json_schema)},
                }
            }
            for spec in config.tools
        ],
        "toolChoice": choice,
    }


def _invoked_model(response: Mapping[str, object], requested: str) -> str:
    """El modelo que respondió. Con un prompt router (2.P), `modelId` es el ARN del router y el
    elegido llega en `trace.promptRouter.invokedModelId` (ARN del perfil de inferencia, cuyo
    último segmento, p. ej. `eu.amazon.nova-pro-v1:0`, es lo que entiende `PriceTable`)."""
    trace = cast("dict[str, Any]", response.get("trace") or {})
    invoked = (trace.get("promptRouter") or {}).get("invokedModelId")
    return str(invoked) if invoked else requested


class BedrockConverseLLM:
    def __init__(
        self,
        client: BedrockRuntimeClient,
        model_id: str,
        *,
        structured_mode: StructuredMode = "tool",
    ) -> None:
        self._client = client
        self._model_id = model_id
        self._claude_5 = bool(CLAUDE_5.search(model_id))
        self._no_forced_tools = bool(_NO_FORCED_TOOLS.search(model_id))
        # Sin tool use forzado, la salida estructurada solo puede ir por `outputConfig`.
        self._structured_mode: StructuredMode = (
            "native" if self._no_forced_tools else structured_mode
        )
        self._thinking_off = bool(_THINKING_OFF.search(model_id))
        self._prompt_cache = bool(_PROMPT_CACHE.search(model_id))

    @classmethod
    def from_settings(
        cls,
        settings: BedrockSettings,
        *,
        model_id: str,
        structured_mode: StructuredMode = "tool",
    ) -> Self:
        session = boto3.Session(profile_name=settings.profile or None, region_name=settings.region)
        # Sin reintentos de botocore: los reintentos y el fallback son del gateway.
        client = session.client(
            "bedrock-runtime",
            config=Config(retries={"max_attempts": 1, "mode": "standard"}, read_timeout=120),
        )
        return cls(client, model_id, structured_mode=structured_mode)

    def _build_request(
        self,
        messages: Sequence[ChatMessage],
        temperature: float,
        max_tokens: int | None,
        response_schema: ResponseSchema | None,
        tools: ToolConfig | None = None,
    ) -> ConverseRequestTypeDef:
        if tools is not None and response_schema is not None and self._structured_mode == "tool":
            raise LLMError("En modo 'tool', Bedrock no combina tools y structured output.")
        system: list[SystemContentBlockTypeDef] = []
        conversation: list[MessageTypeDef] = []
        for message in messages:
            if message.role is Role.SYSTEM:
                system.append({"text": message.content})
                if message.cache_checkpoint and self._prompt_cache:
                    system.append({"cachePoint": {"type": "default"}})
                continue
            # Los resultados de tools viajan en un turno `user` y Converse exige alternar roles:
            # mensajes seguidos del mismo rol (p. ej. llamadas en paralelo) se agrupan.
            role: Literal["user", "assistant"] = (
                "assistant" if message.role is Role.ASSISTANT else "user"
            )
            content = _content(message, cache=self._prompt_cache)
            if conversation and conversation[-1]["role"] == role:
                conversation[-1] = {
                    "role": role,
                    "content": [*conversation[-1]["content"], *content],
                }
            else:
                conversation.append({"role": role, "content": content})

        if tools is not None and tools.choice != "auto" and self._no_forced_tools:
            raise LLMError(f"{self._model_id} no admite tool use forzado: usa choice='auto'.")
        inference: InferenceConfigurationTypeDef = {}
        if not self._claude_5:
            inference["temperature"] = temperature
        if max_tokens is not None:
            inference["maxTokens"] = max_tokens
        request: ConverseRequestTypeDef = {"modelId": self._model_id, "messages": conversation}
        if inference:
            request["inferenceConfig"] = inference
        if self._thinking_off:
            request["additionalModelRequestFields"] = {"thinking": {"type": "disabled"}}
        if system:
            request["system"] = system
        if tools is not None:
            request["toolConfig"] = _tool_configuration(tools)
        if response_schema is not None:
            if self._structured_mode == "native":
                request["outputConfig"] = {
                    "textFormat": {
                        "type": "json_schema",
                        "structure": {
                            "jsonSchema": {
                                "name": response_schema.name,
                                "schema": json.dumps(response_schema.json_schema),
                            }
                        },
                    }
                }
            else:
                request["toolConfig"] = {
                    "tools": [
                        {
                            "toolSpec": {
                                "name": response_schema.name,
                                "description": response_schema.description
                                or f"Devuelve la respuesta como {response_schema.name}.",
                                "inputSchema": {"json": dict(response_schema.json_schema)},
                            }
                        }
                    ],
                    "toolChoice": {"tool": {"name": response_schema.name}},
                }
        return request

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        response_schema: ResponseSchema | None = None,
        tools: ToolConfig | None = None,
    ) -> LLMResponse:
        request = self._build_request(messages, temperature, max_tokens, response_schema, tools)
        started = time.perf_counter()
        try:
            # boto3 es síncrono: se ejecuta en un hilo para no bloquear el event loop.
            response = await asyncio.to_thread(lambda: self._client.converse(**request))
        except (ClientError, BotoCoreError) as exc:
            raise _to_llm_error(exc) from exc
        latency_ms = (time.perf_counter() - started) * 1000
        if tools is not None:
            content, tool_calls = _extract_turn(response)
        else:
            content, tool_calls = _extract_content(response), ()
        return LLMResponse(
            content=content,
            model=_invoked_model(response, self._model_id),
            usage=_extract_usage(response),
            provider="aws",
            latency_ms=latency_ms,
            finish_reason=response["stopReason"],
            tool_calls=tool_calls,
        )

    async def stream(
        self,
        messages: Sequence[ChatMessage],
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> AsyncGenerator[LLMStreamEvent, None]:
        """ConverseStream. boto3 es síncrono: un hilo lee el `EventStream` y pasa cada evento
        al event loop por una cola; si el consumidor corta, el hilo deja de leer."""
        request = self._build_request(messages, temperature, max_tokens, None)
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[object] = asyncio.Queue()
        stop = threading.Event()

        def produce() -> None:
            try:
                response = self._client.converse_stream(**request)  # type: ignore[arg-type]
                for event in response["stream"]:
                    if stop.is_set():
                        break
                    loop.call_soon_threadsafe(queue.put_nowait, event)
            except Exception as exc:
                loop.call_soon_threadsafe(queue.put_nowait, exc)
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, _END)

        started = time.perf_counter()
        reader = loop.run_in_executor(None, produce)
        model = self._model_id
        parts: list[str] = []
        usage: dict[str, int] = {}
        stop_reason: str | None = None
        try:
            while (item := await queue.get()) is not _END:
                if isinstance(item, ClientError | BotoCoreError):
                    raise _to_llm_error(item) from item
                if isinstance(item, Exception):
                    raise item
                event = cast("dict[str, Any]", item)
                if "contentBlockDelta" in event:
                    text = event["contentBlockDelta"]["delta"].get("text")
                    if text:
                        parts.append(text)
                        yield TextDelta(text)
                elif "messageStop" in event:
                    stop_reason = event["messageStop"].get("stopReason")
                elif "metadata" in event:
                    usage = event["metadata"].get("usage", {})
                    model = _invoked_model(event["metadata"], model)
        finally:
            stop.set()
            reader.cancel()
        read = usage.get("cacheReadInputTokens", 0)
        write = usage.get("cacheWriteInputTokens", 0)
        yield LLMResponse(
            content="".join(parts),
            model=model,
            usage=TokenUsage(
                input_tokens=usage.get("inputTokens", 0) + read + write,
                output_tokens=usage.get("outputTokens", 0),
                cached_input_tokens=read,
                cache_write_tokens=write,
            ),
            provider="aws",
            latency_ms=(time.perf_counter() - started) * 1000,
            finish_reason=stop_reason,
        )


def _extract_turn(response: ConverseResponseTypeDef) -> tuple[str, tuple[ToolCall, ...]]:
    message = response["output"].get("message")
    blocks = message["content"] if message else []
    text = "".join(block.get("text", "") for block in blocks)
    calls = tuple(
        ToolCall(
            id=block["toolUse"]["toolUseId"],
            name=block["toolUse"]["name"],
            arguments=json.dumps(block["toolUse"]["input"], ensure_ascii=False),
        )
        for block in blocks
        if "toolUse" in block
    )
    return text, calls


def _extract_content(response: ConverseResponseTypeDef) -> str:
    message = response["output"].get("message")
    blocks = message["content"] if message else []
    for block in blocks:
        if "toolUse" in block:
            return json.dumps(block["toolUse"]["input"], ensure_ascii=False)
    return "".join(block.get("text", "") for block in blocks)


def _extract_usage(response: ConverseResponseTypeDef) -> TokenUsage:
    usage = response["usage"]
    read = usage.get("cacheReadInputTokens", 0)
    write = usage.get("cacheWriteInputTokens", 0)
    # Bedrock excluye de inputTokens lo leído/escrito en caché; lo sumamos (semántica OpenAI).
    return TokenUsage(
        input_tokens=usage["inputTokens"] + read + write,
        output_tokens=usage["outputTokens"],
        cached_input_tokens=read,
        cache_write_tokens=write,
    )
