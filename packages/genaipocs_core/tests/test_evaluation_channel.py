"""Canal de evaluación (pasada 12.P6): el contenido del agente evaluado sale, redactado, como
evento `gen_ai.client.inference.operation.details` enlazado al span `chat`, y los spans siguen
sin contenido."""

from __future__ import annotations

import json

from opentelemetry.sdk.trace import TracerProvider

from genaipocs_core.adapters.memory import FakeLLM
from genaipocs_core.adapters.otel import (
    OTelTelemetry,
    build_evaluation_provider,
    configure_telemetry,
    in_memory_log_exporter,
    recording_telemetry,
)
from genaipocs_core.application.llm import ObservedLLM, PriceTable
from genaipocs_core.application.llm.streaming import stream_from
from genaipocs_core.application.telemetry import (
    NullTelemetry,
    TelemetryLLMTracer,
    agent_scope,
    genai,
)
from genaipocs_core.config import Settings, TelemetrySettings
from genaipocs_core.ports import ChatMessage, Role

AGENT = "genaipocs-booking-agent"
PROMPT = [
    ChatMessage(Role.SYSTEM, "Eres el agente."),
    ChatMessage(Role.USER, "Soy ana@example.com"),
]


def _llm(answer: str = "Te escribo a ana@example.com") -> ObservedLLM:
    return ObservedLLM(
        FakeLLM([answer], model="gpt-4.1-mini"),
        tracer=TelemetryLLMTracer(),
        prices=PriceTable(),
        name="azure:cheap",
    )


async def test_only_the_evaluated_agent_emits_the_event() -> None:
    with recording_telemetry(eval_agent=AGENT) as recorded:
        await _llm().complete(PROMPT)  # sin agente
        with agent_scope("genaipocs-triage-agent"):
            await _llm().complete(PROMPT)
        with agent_scope(AGENT):
            await _llm().complete(PROMPT)

    (record,) = recorded.evaluation_events()
    assert record.log_record.attributes is not None
    assert record.log_record.attributes[genai.AGENT_NAME] == AGENT
    assert len(recorded.exporter.get_finished_spans()) == 3


async def test_event_is_redacted_linked_to_the_chat_span_and_spans_stay_clean() -> None:
    with recording_telemetry(eval_agent=AGENT) as recorded, agent_scope(AGENT):
        await _llm().complete(PROMPT)

    (record,) = recorded.evaluation_events()
    (chat,) = recorded.exporter.get_finished_spans()
    log = record.log_record
    attributes = dict(log.attributes or {})
    assert record.instrumentation_scope is not None
    assert record.instrumentation_scope.name == genai.EVALUATION_SCOPE
    assert log.event_name == genai.INFERENCE_DETAILS_EVENT
    assert (log.trace_id, log.span_id) == (chat.context.trace_id, chat.context.span_id)
    assert attributes[genai.OPERATION_NAME] == "chat"
    assert attributes[genai.REQUEST_MODEL] == "gpt-4.1-mini"
    prompt = json.loads(str(attributes[genai.INPUT_MESSAGES]))
    output = json.loads(str(attributes[genai.OUTPUT_MESSAGES]))
    assert prompt[1]["parts"][0]["content"] == "Soy <EMAIL_ADDRESS>"
    assert output[0]["parts"][0]["content"] == "Te escribo a <EMAIL_ADDRESS>"
    assert "ana@example.com" not in str(attributes)
    # El canal no cambia la regla de la fase 11: sin captura, el span no lleva contenido.
    assert genai.INPUT_MESSAGES not in (chat.attributes or {})
    assert genai.OUTPUT_MESSAGES not in (chat.attributes or {})


async def test_streamed_generation_emits_one_event() -> None:
    with recording_telemetry(eval_agent=AGENT) as recorded, agent_scope(AGENT):
        events = [event async for event in stream_from(_llm("hola"), PROMPT)]

    assert events
    (record,) = recorded.evaluation_events()
    output = json.loads(str((record.log_record.attributes or {})[genai.OUTPUT_MESSAGES]))
    assert output[0]["parts"][0]["content"] == "hola"


async def test_channel_off_by_default() -> None:
    with recording_telemetry() as recorded, agent_scope(AGENT):
        assert not recorded.telemetry.evaluating()
        await _llm().complete(PROMPT)

    assert recorded.evaluation_events() == []
    assert not NullTelemetry().evaluating()


def test_evaluation_provider_carries_the_service_resource() -> None:
    exporter = in_memory_log_exporter()
    provider = build_evaluation_provider(
        TelemetrySettings(eval_agent=AGENT),
        service_name="booking_agent",
        environment="dev",
        exporters=[exporter],
    )
    telemetry = OTelTelemetry(
        TracerProvider().get_tracer("test"),
        evaluation=provider.get_logger(genai.EVALUATION_SCOPE),
        eval_agent=AGENT,
    )
    with agent_scope(AGENT), telemetry.span("chat x") as span:
        telemetry.evaluation_event(span, model="m", input_messages="[]", output_messages="[]")
    provider.force_flush()

    (record,) = exporter.get_finished_logs()
    assert record.resource.attributes["service.name"] == "booking_agent"
    assert record.resource.attributes["deployment.environment.name"] == "dev"


def test_configure_telemetry_without_exporter_does_not_open_the_channel() -> None:
    settings = Settings(telemetry=TelemetrySettings(exporter="none", eval_agent=AGENT))

    telemetry = configure_telemetry(settings, service_name="booking_agent")

    assert not telemetry.evaluating()
