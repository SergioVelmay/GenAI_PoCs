"""Una escucha muerta para el worker; un mensaje que no se puede confirmar, no (14 B.6c)."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from azure.servicebus.exceptions import MessageLockLostError, ServiceBusAuthorizationError
from botocore.exceptions import ClientError
from confluent_kafka import KafkaError, KafkaException
from google.api_core import exceptions as google
from google.pubsub_v1.types import (
    DeadLetterPolicy,
    PubsubMessage,
    PullResponse,
    ReceivedMessage,
    Subscription,
)

from genaipocs_core.adapters import kafka
from genaipocs_core.adapters.kafka import KafkaMessageBus
from genaipocs_core.adapters.memory import InMemoryMessageBus
from genaipocs_core.adapters.pubsub import PubSubMessageBus
from genaipocs_core.adapters.servicebus import ServiceBusMessageBus
from genaipocs_core.adapters.sqs import SqsMessageBus
from genaipocs_core.application.telemetry.messaging import TracedMessageBus
from genaipocs_core.ports import ListenerStoppedError, Message, MessageBusPort

TOPIC = "support.emails"
GOOD, POISON = b'{"n": 1}', b"no es json"


class Script:
    """Lo que da el broker en cada recepción: un cuerpo o un error. Después, nada."""

    def __init__(self, *steps: bytes | Exception, settle_errors: int = 0) -> None:
        self.steps = list(steps)
        self.settle_errors = settle_errors
        self.settled: list[str] = []

    def receive(self) -> bytes | None:
        if not self.steps:
            return None
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    def settle(self, operation: str, error: Exception) -> None:
        if self.settle_errors:
            self.settle_errors -= 1
            raise error
        self.settled.append(operation)


def servicebus(script: Script) -> MessageBusPort:
    class Receiver:
        async def receive_messages(self, **_: Any) -> list[Any]:
            await asyncio.sleep(0.001)
            body = script.receive()
            if body is None:
                return []
            return [
                SimpleNamespace(
                    message_id="m", delivery_count=0, body=[body], application_properties={}
                )
            ]

        async def complete_message(self, _: Any) -> None:
            script.settle("complete", MessageLockLostError())

        async def dead_letter_message(self, _: Any, **__: Any) -> None:
            script.settle("dlq", MessageLockLostError())

        async def close(self) -> None: ...

    class Client:
        def get_queue_receiver(self, *_: Any, **__: Any) -> Receiver:
            return Receiver()

        async def close(self) -> None: ...

    return ServiceBusMessageBus(Client())  # type: ignore[arg-type]


def sqs(script: Script) -> MessageBusPort:
    refused = ClientError({"Error": {"Code": "ReceiptHandleIsInvalid"}}, "DeleteMessage")
    policy = json.dumps({"deadLetterTargetArn": "arn:aws:sqs:eu-north-1:000000000000:dlq"})

    def receive(**_: Any) -> dict[str, Any]:
        time.sleep(0.001)
        body = script.receive()
        if body is None:
            return {}
        return {"Messages": [{"MessageId": "m", "ReceiptHandle": "r", "Body": body.decode()}]}

    client = SimpleNamespace(
        get_queue_url=lambda **request: {"QueueUrl": request["QueueName"]},
        get_queue_attributes=lambda **_: {"Attributes": {"RedrivePolicy": policy}},
        receive_message=receive,
        delete_message=lambda **_: script.settle("delete", refused),
        send_message=lambda **_: script.settle("dlq", refused),
    )
    return SqsMessageBus(client)  # type: ignore[arg-type]


def pubsub(script: Script) -> MessageBusPort:
    down = google.ServiceUnavailable("sin servicio")  # type: ignore[no-untyped-call]

    class Client:
        transport = SimpleNamespace(close=lambda: asyncio.sleep(0))

        async def get_subscription(self, **_: Any) -> Subscription:
            return Subscription(dead_letter_policy=DeadLetterPolicy(dead_letter_topic="dlq"))

        async def pull(self, **_: Any) -> PullResponse:
            await asyncio.sleep(0.001)
            body = script.receive()
            if body is None:
                return PullResponse()
            message = PubsubMessage(data=body, message_id="m")
            return PullResponse(received_messages=[ReceivedMessage(ack_id="a", message=message)])

        async def acknowledge(self, **_: Any) -> None:
            script.settle("ack", down)

        async def publish(self, **_: Any) -> None:
            script.settle("dlq", down)

    client: Any = Client()
    return PubSubMessageBus(client, client, project="genaipocs-test")


type Opener = Callable[[Script], MessageBusPort]
REFUSED: dict[Opener, Exception] = {
    servicebus: ServiceBusAuthorizationError(message="'Listen' claim(s) are required"),
    sqs: ClientError({"Error": {"Code": "AccessDenied"}}, "ReceiveMessage"),
    pubsub: google.PermissionDenied("sin permiso"),  # type: ignore[no-untyped-call]
}
brokers = pytest.mark.parametrize("opener", REFUSED, ids=lambda o: o.__name__)


async def _still_listening(bus: MessageBusPort) -> bool:
    watching = asyncio.create_task(bus.watch())
    done, _ = await asyncio.wait({watching}, timeout=0.05)
    watching.cancel()
    return not done


@brokers
async def test_a_listener_that_cannot_receive_is_reported(opener: Opener) -> None:
    bus = opener(Script(REFUSED[opener]))

    await bus.subscribe(TOPIC, lambda _: asyncio.sleep(0))

    async with asyncio.timeout(5):
        with pytest.raises(ListenerStoppedError, match=TOPIC) as caught:
            await bus.watch()
        await bus.close()
    assert caught.value.__cause__ is REFUSED[opener]


@brokers
@pytest.mark.parametrize("first", [GOOD, POISON], ids=["confirmar", "dlq"])
async def test_a_message_that_cannot_be_settled_does_not_stop_the_listener(
    opener: Opener, first: bytes
) -> None:
    script = Script(first, GOOD, settle_errors=1)
    bus = opener(script)
    handled: list[Message] = []

    async def handler(message: Message) -> None:
        handled.append(message)

    await bus.subscribe(TOPIC, handler)
    async with asyncio.timeout(5):
        while not script.settled:  # noqa: ASYNC110 (SQS lo rellena desde otro hilo)
            await asyncio.sleep(0.005)

    assert len(handled) == (2 if first is GOOD else 1)
    assert await _still_listening(bus)
    await bus.close()


@brokers
async def test_closing_is_not_a_failure(opener: Opener) -> None:
    bus = opener(Script())
    await bus.subscribe(TOPIC, lambda _: asyncio.sleep(0))
    await asyncio.sleep(0.02)

    await bus.close()

    assert await _still_listening(bus)


# ---------- Kafka: los errores llegan como mensaje o por `error_cb`, no como excepción ----------


class FakeConsumer:
    """Cada paso de `poll`: un cuerpo, un error en el mensaje o un error de conexión."""

    steps: list[Any]
    committed: int
    closed: bool

    def __init__(self, config: dict[str, Any]) -> None:
        self.on_error = config["error_cb"]
        type(self).committed, type(self).closed = 0, False

    def subscribe(self, _: list[str]) -> None: ...

    def poll(self, _: float) -> Any:
        time.sleep(0.001)
        if not self.steps:
            return None
        kind, value = self.steps.pop(0)
        if kind == "conexión":
            self.on_error(value)
            return None
        return SimpleNamespace(
            error=lambda: value if kind == "error" else None,
            value=lambda: value,
            key=lambda: None,
            headers=lambda: (
                [("published_at", b"ayer"), ("traceparent", b"\xff")] if kind == "cabeceras" else []
            ),
            partition=lambda: 0,
            offset=lambda: 1,
        )

    def commit(self, **_: Any) -> None:
        type(self).committed += 1

    def close(self) -> None:
        type(self).closed = True


class FakeProducer:
    def __init__(self, error: KafkaError | None = None) -> None:
        self.error, self.topics = error, list[str]()

    def produce(self, topic: str, *_: Any, on_delivery: Any, **__: Any) -> None:
        self.topics.append(topic)
        on_delivery(self.error, None)

    def flush(self, _: float) -> int:
        return 0


def _kafka(
    monkeypatch: pytest.MonkeyPatch, *steps: Any, producer: FakeProducer | None = None
) -> KafkaMessageBus:
    monkeypatch.setattr(kafka, "Consumer", FakeConsumer)
    monkeypatch.setattr(FakeConsumer, "steps", list(steps), raising=False)
    fake: Any = producer or FakeProducer()
    return KafkaMessageBus({}, max_deliveries=1, retry_delay_ms=0, producer=fake)


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("error", KafkaError.TOPIC_AUTHORIZATION_FAILED),
        ("error", KafkaError.GROUP_AUTHORIZATION_FAILED),
        ("conexión", KafkaError._AUTHENTICATION),
    ],
)
async def test_kafka_without_permission_is_reported(
    monkeypatch: pytest.MonkeyPatch, kind: str, code: int
) -> None:
    bus = _kafka(monkeypatch, (kind, KafkaError(code)))
    await bus.subscribe(TOPIC, lambda _: asyncio.sleep(0))

    async with asyncio.timeout(5):
        with pytest.raises(ListenerStoppedError) as caught:
            await bus.watch()
        await bus.close()
    assert isinstance(caught.value.__cause__, KafkaException)
    assert FakeConsumer.closed


async def test_kafka_keeps_listening_after_a_passing_error(monkeypatch: pytest.MonkeyPatch) -> None:
    passing = KafkaError(KafkaError._TRANSPORT)
    bus = _kafka(monkeypatch, ("error", passing), ("conexión", passing), ("mensaje", GOOD))
    handled = asyncio.Event()

    async def handler(_: Message) -> None:
        handled.set()

    await bus.subscribe(TOPIC, handler)
    async with asyncio.timeout(5):
        await handled.wait()
    assert await _still_listening(bus)
    await bus.close()
    assert await _still_listening(bus)


async def test_kafka_sends_broken_headers_to_the_dlq(monkeypatch: pytest.MonkeyPatch) -> None:
    producer = FakeProducer()
    bus = _kafka(monkeypatch, ("cabeceras", GOOD), producer=producer)
    await bus.subscribe(TOPIC, lambda _: asyncio.sleep(0))

    async with asyncio.timeout(5):
        while not FakeConsumer.committed:  # noqa: ASYNC110 (se rellena desde otro hilo)
            await asyncio.sleep(0.005)
    assert producer.topics == [f"{TOPIC}.dlq"]
    assert await _still_listening(bus)
    await bus.close()


async def test_kafka_stops_without_confirming_if_the_dlq_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """El offset es uno por partición: confirmar el siguiente daría por leído este."""
    producer = FakeProducer(KafkaError(KafkaError._MSG_TIMED_OUT))
    bus = _kafka(monkeypatch, ("mensaje", POISON), ("mensaje", GOOD), producer=producer)
    await bus.subscribe(TOPIC, lambda _: asyncio.sleep(0))

    async with asyncio.timeout(5):
        with pytest.raises(ListenerStoppedError):
            await bus.watch()
    assert FakeConsumer.committed == 0


# ---------- El envoltorio de trazas ----------


async def test_the_traced_bus_reports_the_failure_of_the_inner_one() -> None:
    inner = InMemoryMessageBus()
    cause = PermissionError("sin permiso")
    inner.listeners.fail(TOPIC, cause)

    async with asyncio.timeout(5):
        with pytest.raises(ListenerStoppedError) as caught:
            await TracedMessageBus(inner, system="memory").watch()
    assert caught.value.__cause__ is cause
