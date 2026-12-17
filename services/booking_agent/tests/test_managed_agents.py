from __future__ import annotations

import io
import json
from typing import Any

import boto3
import httpx
import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber
from openai import AsyncOpenAI

from booking_agent.flavors import create_agent
from booking_agent.flavors.foundry import FoundryAgent
from booking_agent.managed.agent_runtime import AgentRuntimeClient, HttpRuntimeClient
from booking_agent.managed.agent_runtime import create_runtime_app as create_agent_runtime_app
from booking_agent.managed.agent_runtime import runtime_session_id as agent_runtime_session
from booking_agent.managed.agentcore import (
    SESSION_HEADER,
    USER_HEADER,
    BotoRuntimeInvoker,
    HttpRuntimeInvoker,
    create_runtime_app,
    runtime_session_id,
)
from booking_agent.managed.foundry import (
    FoundryAgentService,
    LocalAgentService,
    agent_definition,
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
from genaipocs_core.ports import Role, TokenUsage, ToolCall
from genaipocs_core.ports.memory import ThreadAccessError

ANA = ToolContext(customer_id="cus_1")
BOB = ToolContext(customer_id="cus_2")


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


def _foundry(deps: AgentDeps) -> tuple[FoundryAgent, LocalAgentService]:
    definition = agent_definition(deps.spec.system_prompt, deps.spec.tools, model="m")
    service = LocalAgentService(deps.llm, definition)
    return FoundryAgent(deps, service), service


def test_agent_definition_publishes_the_same_tool_schemas() -> None:
    deps = _deps(FakeLLM())

    definition = agent_definition(deps.spec.system_prompt, deps.spec.tools, model="gpt-4.1-mini")

    assert definition["kind"] == "prompt" and definition["model"] == "gpt-4.1-mini"
    assert [t["name"] for t in definition["tools"]] == deps.spec.tools.names
    get_order = next(t for t in definition["tools"] if t["name"] == "get_order")
    assert get_order["parameters"] == dict(deps.spec.tools.get("get_order").spec().json_schema)  # type: ignore[union-attr]


async def test_foundry_keeps_history_in_the_service_and_owns_threads() -> None:
    llm = FakeLLM([[ToolCall("c1", "list_my_orders", '{"limit": 1}')], "Sin pedidos.", "Hola."])
    preferences = InMemoryPreferenceStore({"cus_1": {"language": "es"}})
    deps = _deps(llm, preferences)
    agent, service = _foundry(deps)

    first = await agent.respond("t1", "mis pedidos", ANA)
    second = await agent.respond("t1", "gracias", ANA)

    assert (first.answer, second.answer) == ("Sin pedidos.", "Hola.")
    assert deps.executor.journal[0].call.name == "list_my_orders"
    # Turno 2: el servicio reenvía TODO el historial (no hay compactación del cliente).
    prompt = llm.calls[2]
    assert prompt[0].content == deps.spec.system_prompt
    assert [m.content for m in prompt if m.role is Role.USER] == ["mis pedidos", "gracias"]
    assert sum("language: es" in m.content for m in prompt if m.role is Role.SYSTEM) == 2
    [conversation] = service.conversations.values()
    assert [i["type"] for i in conversation].count("function_call_output") == 1
    with pytest.raises(ThreadAccessError):
        await agent.respond("t1", "me cuelo", BOB)


async def test_foundry_max_iterations_closes_the_conversation_without_another_call() -> None:
    loop = [[ToolCall(f"c{i}", "list_my_orders", '{"limit": 1}')] for i in range(10)]
    llm = FakeLLM(loop)
    deps = _deps(llm)
    agent, service = _foundry(deps)

    turn = await agent.respond("t1", "pedidos", ANA)

    assert turn.stop_reason == "max_iterations" and turn.answer == deps.spec.fallback_answer
    assert len(llm.calls) == deps.spec.max_iterations == len(deps.executor.journal)
    [conversation] = service.conversations.values()
    assert conversation[-2]["type"] == "function_call_output"
    assert conversation[-1] == {
        "type": "message",
        "role": "assistant",
        "content": deps.spec.fallback_answer,
    }


async def test_foundry_service_speaks_the_responses_api() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/conversations"):
            return httpx.Response(200, json={"id": "conv_1", "object": "conversation"})
        call = {
            "type": "function_call",
            "id": "fc_1",
            "call_id": "c1",
            "name": "get_order",
            "arguments": '{"order_id": "o1"}',
            "status": "completed",
        }
        usage = {
            "input_tokens": 1200,
            "input_tokens_details": {"cached_tokens": 1024},
            "output_tokens": 15,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 1215,
        }
        return httpx.Response(
            200,
            json={
                "id": "resp_1",
                "object": "response",
                "status": "completed",
                "output": [call],
                "usage": usage,
            },
        )

    client = AsyncOpenAI(
        api_key="test",
        base_url="https://proyecto.local/openai/v1",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    service = FoundryAgentService(client, "genaipocs-booking-agent")

    conversation = await service.create_conversation()
    reply = await service.respond(
        conversation, [{"type": "message", "role": "user", "content": "x"}]
    )

    assert conversation == "conv_1"
    assert reply.calls == (ToolCall("c1", "get_order", '{"order_id": "o1"}'),)
    # Los tokens que factura el servicio: base para comparar su historial con el nuestro.
    assert reply.usage == TokenUsage(1200, 15, cached_input_tokens=1024)
    body = json.loads(requests[1].content)
    assert body["conversation"] == "conv_1"
    assert body["agent_reference"] == {"name": "genaipocs-booking-agent", "type": "agent_reference"}


async def test_agentcore_runtime_app_follows_the_http_contract() -> None:
    deps = _deps(FakeLLM(["hola", "otra"]))
    app = create_runtime_app(create_agent("native", deps))
    session = runtime_session_id("cus_1", "t1")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://runtime"
    ) as http:
        assert (await http.get("/ping")).json() == {"status": "Healthy"}
        # Sin el usuario que pone AgentCore no hay identidad: se rechaza.
        missing = await http.post(
            "/invocations", json={"prompt": "x"}, headers={SESSION_HEADER: session}
        )
        assert missing.status_code == 422
        invoker = HttpRuntimeInvoker(http)
        result = await invoker.invoke(session_id=session, user_id="cus_1", prompt="hola")
        assert (result.response, result.stop_reason) == ("hola", "answer")
        assert result.ai_generated  # AI Act, art. 50.1 (S.6)
        # La misma sesión con otro usuario: el sabor del contenedor detecta el dueño ajeno.
        with pytest.raises(ThreadAccessError):
            await invoker.invoke(session_id=session, user_id="cus_2", prompt="me cuelo")
        bad = await http.post(
            "/invocations",
            json={"prompt": "x"},
            headers={SESSION_HEADER: "corta", USER_HEADER: "cus_1"},
        )
        assert bad.status_code == 422


async def test_agentcore_sessions_are_isolated_per_customer() -> None:
    deps = _deps(FakeLLM(["para Ana", "para Bob"]))
    agent = create_agent("agentcore", deps)

    await agent.respond("t1", "hola", ANA)
    await agent.respond("t1", "hola", BOB)

    assert runtime_session_id("cus_1", "t1") != runtime_session_id("cus_2", "t1")
    assert len(runtime_session_id("cus_1", "t1")) >= 33
    # Bob no ve el turno de Ana aunque use el mismo identificador de hilo.
    assert [m.content for m in deps.llm.calls[1] if m.role is Role.USER] == ["hola"]  # type: ignore[attr-defined]


async def test_boto_invoker_calls_invoke_agent_runtime() -> None:
    client = boto3.client(
        "bedrock-agentcore",
        region_name="eu-west-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    arn = "arn:aws:bedrock-agentcore:eu-west-1:123456789012:runtime/genaipocs_agent-a1b2c3d4e5"
    session = runtime_session_id("cus_1", "t1")
    payload = json.dumps({"response": "hola", "stop_reason": "answer", "compacted": False}).encode()
    response: dict[str, Any] = {
        "runtimeSessionId": session,
        "contentType": "application/json",
        "statusCode": 200,
        "response": StreamingBody(io.BytesIO(payload), len(payload)),
    }
    with Stubber(client) as stubber:
        stubber.add_response(
            "invoke_agent_runtime",
            response,
            {
                "agentRuntimeArn": arn,
                "runtimeSessionId": session,
                "runtimeUserId": "cus_1",
                "contentType": "application/json",
                "accept": "application/json",
                "payload": b'{"prompt": "hola"}',
            },
        )
        result = await BotoRuntimeInvoker(client, arn).invoke(
            session_id=session, user_id="cus_1", prompt="hola"
        )

    assert result.response == "hola" and result.status == "success"


async def test_agent_runtime_app_follows_the_container_contract() -> None:
    deps = _deps(FakeLLM(["hola"]))
    app = create_agent_runtime_app(create_agent("adk", deps))
    session = agent_runtime_session("cus_1", "t1")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://runtime"
    ) as http:
        assert (await http.get("/")).json() == {"status": "ok"}
        # Sin usuario no hay identidad, y solo existe el método `query`.
        missing = await http.post(
            "/api/reasoning_engine",
            json={"class_method": "query", "input": {"session_id": session, "message": "x"}},
        )
        assert missing.status_code == 422
        other = await http.post(
            "/api/reasoning_engine",
            json={
                "class_method": "stream_query",
                "input": {"user_id": "cus_1", "session_id": session, "message": "x"},
            },
        )
        assert other.status_code == 400
        client = HttpRuntimeClient(http)
        result = await client.query(user_id="cus_1", session_id=session, message="hola")
        assert (result.response, result.stop_reason) == ("hola", "answer")
        assert result.ai_generated  # AI Act, art. 50.1 (S.6)
        # La misma sesión con otro usuario: el error viaja dentro de `output` y se tipa.
        with pytest.raises(ThreadAccessError):
            await client.query(user_id="cus_2", session_id=session, message="me cuelo")


async def test_agentplatform_sessions_are_isolated_and_the_emulator_warns(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import booking_agent.flavors.agentplatform as flavor

    flavor._warned = False
    deps = _deps(FakeLLM(["para Ana", "para Bob"]))
    with caplog.at_level("WARNING", logger=flavor.__name__):
        agent = create_agent("agentplatform", deps)
        create_agent("agentplatform", deps)

    await agent.respond("t1", "hola", ANA)
    await agent.respond("t1", "hola", BOB)

    # Avisa una vez de que no toca la nube (lección de Foundry), no una por agente.
    warnings = [r for r in caplog.records if "no toca la nube" in r.getMessage()]
    assert len(warnings) == 1
    assert agent_runtime_session("cus_1", "t1") != agent_runtime_session("cus_2", "t1")
    assert [m.content for m in deps.llm.calls[1] if m.role is Role.USER] == ["hola"]  # type: ignore[attr-defined]


async def test_agent_runtime_client_calls_reasoning_engines_query() -> None:
    engine = "projects/p/locations/europe-west4/reasoningEngines/123"
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        output = {"response": "hola", "stop_reason": "answer", "compacted": False}
        return httpx.Response(200, json={"output": output})

    async def token() -> str:
        return "adc-token"

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        result = await AgentRuntimeClient(http, engine, token).query(
            user_id="cus_1", session_id="s1", message="hola"
        )

    [request] = seen
    assert str(request.url) == (
        "https://europe-west4-aiplatform.googleapis.com/v1/"
        "projects/p/locations/europe-west4/reasoningEngines/123:query"
    )
    assert request.headers["Authorization"] == "Bearer adc-token"
    assert json.loads(request.content) == {
        "classMethod": "query",
        "input": {"user_id": "cus_1", "session_id": "s1", "message": "hola"},
    }
    assert result.response == "hola"


def test_declared_class_methods_match_the_container_contract() -> None:
    """`agent_platform.tf` publica `spec.class_methods` desde este fichero (7.G4)."""
    from booking_agent.managed import agent_runtime

    # Si falla: uv run python -m booking_agent.managed.agent_runtime --update
    assert agent_runtime.main([]) == 0
    [method] = json.loads(agent_runtime.CONTRACT_PATH.read_text(encoding="utf-8"))
    assert method["name"] == agent_runtime.CLASS_METHOD
    # Lo que acepta el contenedor es exactamente lo que se declara.
    assert set(method["parameters"]["required"]) == set(agent_runtime.QueryInput.model_fields)
