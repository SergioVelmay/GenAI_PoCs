"""Sabor `harness` (AgentCore harness, pasada 7.P3) con el emulador y un doble de boto3.

El *stream* de los dobles sigue la documentación de las *inline functions*: `contentBlockStart`
con el `toolUse`, la entrada en `contentBlockDelta` y `messageStop` con `stopReason`. Se
sustituye por eventos reales capturados en la primera validación en la nube.
"""

from __future__ import annotations

from typing import Any

import pytest

from booking_agent.flavors import MANAGED_FLAVORS, create_agent
from booking_agent.flavors.agentcore_harness import AgentCoreHarnessAgent
from booking_agent.managed.agentcore import runtime_session_id
from booking_agent.managed.agentcore_harness import (
    HARNESS_NAME,
    BotoHarnessClient,
    HarnessError,
    LocalHarness,
    harness_definition,
    parse_stream,
    tool_results,
    user_text,
)
from booking_agent.runtime import AgentDeps, JournaledExecutor
from booking_agent.spec import build_booking_spec
from genaipocs_core.adapters.local_retrieval import LocalRetrieval
from genaipocs_core.adapters.memory import (
    FakeLLM,
    HashingEmbedding,
    InMemoryCheckpointStore,
    InMemoryPreferenceStore,
    InMemoryUnitOfWork,
)
from genaipocs_core.adapters.ticketing_local import UnitOfWorkTicketing
from genaipocs_core.application.retrieval import RetrievalService
from genaipocs_core.application.tools import ToolContext, build_ticketing_tools
from genaipocs_core.application.tools.loop import ToolExecution
from genaipocs_core.ports import Role, ToolCall
from genaipocs_core.ports.memory import ThreadAccessError

ANA = ToolContext(customer_id="cus_1")
BOB = ToolContext(customer_id="cus_2")
ARN = "arn:aws:bedrock-agentcore:eu-west-1:123456789012:harness/genaipocs_booking_agent-abc"
INLINE = frozenset({"get_order", "list_my_orders"})


def _deps(llm: FakeLLM, preferences: InMemoryPreferenceStore | None = None) -> AgentDeps:
    preferences = preferences or InMemoryPreferenceStore()
    uow = InMemoryUnitOfWork()
    spec = build_booking_spec(
        ticketing_tools=build_ticketing_tools(UnitOfWorkTicketing(lambda: uow)),
        retrieval=RetrievalService(LocalRetrieval([], embeddings=HashingEmbedding(64))),
        preferences=preferences,
    )
    return AgentDeps(
        spec, llm, JournaledExecutor(spec.tools), InMemoryCheckpointStore(), preferences
    )


def _harness(deps: AgentDeps) -> tuple[AgentCoreHarnessAgent, LocalHarness]:
    definition = harness_definition(
        deps.spec.system_prompt, deps.spec.tools, model_id="m", max_iterations=5
    )
    service = LocalHarness(deps.llm, definition)
    return AgentCoreHarnessAgent(deps, service), service


def test_definition_allows_only_our_inline_functions() -> None:
    deps = _deps(FakeLLM())

    definition = harness_definition(
        deps.spec.system_prompt,
        deps.spec.tools,
        model_id="eu.amazon.nova-lite-v1:0",
        max_iterations=5,
    )

    assert definition["harnessName"] == HARNESS_NAME
    assert [t["name"] for t in definition["tools"]] == deps.spec.tools.names
    assert {t["type"] for t in definition["tools"]} == {"inline_function"}
    # Sin la lista, el modelo tendría `shell` y los ficheros de la microVM.
    assert definition["allowedTools"] == [f"@{name}" for name in deps.spec.tools.names]
    assert definition["memory"] == {"disabled": {}}
    get_order = next(t for t in definition["tools"] if t["name"] == "get_order")
    schema = get_order["config"]["inlineFunction"]["inputSchema"]
    assert schema == dict(deps.spec.tools.get("get_order").spec().json_schema)  # type: ignore[union-attr]


def test_harness_is_a_managed_flavor() -> None:
    assert "agentcore_harness" in MANAGED_FLAVORS
    assert isinstance(create_agent("agentcore_harness", _deps(FakeLLM())), AgentCoreHarnessAgent)


async def test_history_lives_in_the_session_and_threads_have_owners() -> None:
    llm = FakeLLM([[ToolCall("c1", "list_my_orders", '{"limit": 1}')], "Sin pedidos.", "Hola."])
    preferences = InMemoryPreferenceStore({"cus_1": {"language": "es"}})
    deps = _deps(llm, preferences)
    agent, service = _harness(deps)

    first = await agent.respond("t1", "mis pedidos", ANA)
    second = await agent.respond("t1", "gracias", ANA)

    assert (first.answer, second.answer) == ("Sin pedidos.", "Hola.")
    assert deps.executor.journal[0].call.name == "list_my_orders"
    # Turno 2: el prompt estable primero y el contexto de sesión como segundo bloque de sistema.
    prompt = llm.calls[2]
    assert prompt[0].content == deps.spec.system_prompt and prompt[0].cache_checkpoint
    assert prompt[1].role is Role.SYSTEM and "language: es" in prompt[1].content
    assert [m.content for m in prompt if m.role is Role.USER] == ["mis pedidos", "gracias"]
    # La sesión se deriva del cliente y del hilo; el resultado de la tool vive en ella.
    [(session, history)] = service.sessions.items()
    assert session == runtime_session_id("cus_1", "t1")
    assert [m.role for m in history].count(Role.TOOL) == 1
    with pytest.raises(ThreadAccessError):
        await agent.respond("t1", "me cuelo", BOB)


async def test_max_iterations_rotates_the_session_instead_of_leaving_it_stuck() -> None:
    limit = _deps(FakeLLM()).spec.max_iterations
    loop = [[ToolCall(f"c{i}", "list_my_orders", '{"limit": 1}')] for i in range(limit)]
    llm = FakeLLM([*loop, "Hola de nuevo."])
    deps = _deps(llm)
    agent, service = _harness(deps)

    turn = await agent.respond("t1", "pedidos", ANA)

    assert turn.stop_reason == "max_iterations" and turn.answer == deps.spec.fallback_answer
    assert len(llm.calls) == deps.spec.max_iterations == len(deps.executor.journal)
    stuck = runtime_session_id("cus_1", "t1")
    assert service.pending[stuck]  # la última llamada queda pendiente en esa sesión

    # El siguiente turno va a una sesión limpia; la vieja rechazaría un mensaje nuevo.
    again = await agent.respond("t1", "hola", ANA)
    assert again.answer == "Hola de nuevo."
    assert runtime_session_id("cus_1", "t1#1") in service.sessions
    with pytest.raises(HarnessError, match="toolResult"):
        await service.invoke(
            session_id=stuck, actor_id="cus_1", messages=[user_text("x")], system=["s"]
        )


async def test_emulator_only_resumes_with_the_pending_results() -> None:
    llm = FakeLLM([[ToolCall("c1", "get_order", "{}"), ToolCall("c2", "get_order", "{}")], "ok"])
    service = LocalHarness(
        llm, harness_definition("s", _deps(FakeLLM()).spec.tools, model_id="m", max_iterations=5)
    )

    reply = await service.invoke(
        session_id="s1", actor_id="cus_1", messages=[user_text("hola")], system=["s"]
    )
    assert reply.stop_reason == "tool_use" and [c.id for c in reply.calls] == ["c1", "c2"]

    half = [ToolExecution(ToolCall("c1", "get_order", "{}"), "{}", None, 1.0)]
    with pytest.raises(HarnessError):
        await service.invoke(
            session_id="s1", actor_id="cus_1", messages=[tool_results(half)], system=["s"]
        )
    both = [
        *half,
        ToolExecution(ToolCall("c2", "get_order", "{}"), '{"error": "x"}', "not_found", 1.0),
    ]
    final = await service.invoke(
        session_id="s1", actor_id="cus_1", messages=[tool_results(both)], system=["s"]
    )

    assert (final.text, final.stop_reason, final.calls) == ("ok", "end_turn", ())
    assert service.sessions["s1"][-2].is_error  # el error viaja como `status: error`
    with pytest.raises(HarnessError, match="sin llamada pendiente"):
        await service.invoke(
            session_id="s1", actor_id="cus_1", messages=[tool_results(both)], system=["s"]
        )


def _tool_use(index: int, use_id: str, name: str, arguments: str) -> list[dict[str, Any]]:
    start = {"toolUse": {"toolUseId": use_id, "name": name, "type": "inline_function"}}
    return [
        {"contentBlockStart": {"contentBlockIndex": index, "start": start}},
        {
            "contentBlockDelta": {
                "contentBlockIndex": index,
                "delta": {"toolUse": {"input": arguments[:5]}},
            }
        },
        {
            "contentBlockDelta": {
                "contentBlockIndex": index,
                "delta": {"toolUse": {"input": arguments[5:]}},
            }
        },
        {"contentBlockStop": {"contentBlockIndex": index}},
    ]


def test_stream_keeps_the_last_message_and_only_inline_calls() -> None:
    events: list[dict[str, Any]] = [
        # Primer mensaje: una tool que ejecuta el propio harness (no es nuestra).
        {"messageStart": {"role": "assistant"}},
        {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": "Busco... "}}},
        *_tool_use(1, "h1", "web_fetch", '{"url": "https://x"}'),
        {"messageStop": {"stopReason": "tool_use"}},
        # Segundo mensaje: texto y dos inline functions troceadas en varios deltas.
        {"messageStart": {"role": "assistant"}},
        {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": "Miro tus pedidos."}}},
        *_tool_use(1, "t1", "list_my_orders", '{"limit": 2}'),
        *_tool_use(2, "t2", "get_order", '{"order_id": "o1"}'),
        {"messageStop": {"stopReason": "tool_use"}},
        {
            "metadata": {
                "usage": {
                    "inputTokens": 900,
                    "outputTokens": 20,
                    "totalTokens": 920,
                    "cacheReadInputTokens": 800,
                }
            }
        },
    ]

    reply = parse_stream(events, INLINE)

    assert reply.text == "Miro tus pedidos."
    assert reply.calls == (
        ToolCall("t1", "list_my_orders", '{"limit": 2}'),
        ToolCall("t2", "get_order", '{"order_id": "o1"}'),
    )
    assert reply.usage is not None and reply.usage.cached_input_tokens == 800


def test_stream_without_handoff_has_no_calls_and_errors_raise() -> None:
    done: list[dict[str, Any]] = [
        {"messageStart": {"role": "assistant"}},
        *_tool_use(0, "t1", "get_order", '{"order_id": "o1"}'),
        {"messageStop": {"stopReason": "end_turn"}},
    ]
    assert parse_stream(done, INLINE).calls == ()

    with pytest.raises(HarnessError, match="maxIterations"):
        parse_stream([{"validationException": {"message": "maxIterations fuera de rango"}}], INLINE)


class FakeBoto:
    def __init__(self, events: list[dict[str, Any]]) -> None:
        self.events = events
        self.requests: list[dict[str, Any]] = []

    def invoke_harness(self, **kwargs: Any) -> dict[str, Any]:
        self.requests.append(kwargs)
        return {"stream": iter(self.events)}


async def test_boto_client_sends_session_actor_and_system_blocks() -> None:
    boto = FakeBoto(
        [
            {"messageStart": {"role": "assistant"}},
            {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": "Hola"}}},
            {"messageStop": {"stopReason": "end_turn"}},
        ]
    )
    client = BotoHarnessClient(boto, ARN, INLINE)  # type: ignore[arg-type]

    reply = await client.invoke(
        session_id="genaipocs-" + "a" * 64,
        actor_id="cus_1",
        messages=[user_text("hola")],
        system=["prompt", "- language: es"],
    )

    assert reply.text == "Hola" and reply.stop_reason == "end_turn"
    [request] = boto.requests
    assert request["harnessArn"] == ARN and request["actorId"] == "cus_1"
    assert request["systemPrompt"] == [{"text": "prompt"}, {"text": "- language: es"}]
    assert request["messages"] == [{"role": "user", "content": [{"text": "hola"}]}]


def test_terraform_contract_matches_the_agent_spec() -> None:
    """`agentcore_harness.tf` crea el harness desde este fichero (7.P4)."""
    import json

    from booking_agent.flavors import agentcore_harness

    # Si falla: uv run python -m booking_agent.flavors.agentcore_harness --update
    assert agentcore_harness.main([]) == 0
    published = json.loads(agentcore_harness.CONTRACT_PATH.read_text(encoding="utf-8"))
    assert "model" not in published  # lo fija Terraform
    assert published["allowedTools"] == [f"@{t['name']}" for t in published["tools"]]
    assert published["memory"] == {"disabled": {}}
