"""Contrato del puerto de mensajería: las mismas garantías en RabbitMQ, SQS, Service Bus, Pub/Sub
y Kafka.

1. Entrega y confirmación.  2. Reintento de fallos transitorios.
3. DLQ al agotar las entregas.  4. DLQ directa para errores permanentes.

Cada broker se salta si su emulador no está arrancado:
    docker compose up -d                                # RabbitMQ
    docker compose --profile sqs up -d                  # ElasticMQ
    docker compose --profile aws up -d                  # SQS en el AWS Emulator (G→13.2)
    docker compose --profile servicebus up -d           # Service Bus (requiere aceptar la EULA)
    docker compose --profile pubsub up -d               # Pub/Sub (fase 3.G1)
    docker compose --profile eventhubs up -d            # Kafka en Event Hubs (3.P6; EULA)
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import socket
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import aio_pika
import boto3
import grpc
import pytest
from azure.servicebus import ServiceBusSubQueue
from azure.servicebus.aio import ServiceBusClient
from confluent_kafka import Consumer, TopicPartition
from google.api_core import exceptions as google_exceptions
from google.pubsub_v1 import PublisherAsyncClient, SubscriberAsyncClient
from google.pubsub_v1.services.publisher.transports.grpc_asyncio import (
    PublisherGrpcAsyncIOTransport,
)
from google.pubsub_v1.services.subscriber.transports.grpc_asyncio import (
    SubscriberGrpcAsyncIOTransport,
)

from genaipocs_core.adapters.kafka import (
    KafkaMessageBus,
    client_config,
    dead_letter_topic,
    decode_headers,
)
from genaipocs_core.adapters.otel import recording_telemetry
from genaipocs_core.adapters.pubsub import (
    LOCAL_PROJECT,
    PubSubMessageBus,
    subscription_path,
    topic_path,
)
from genaipocs_core.adapters.rabbitmq import RabbitMQMessageBus
from genaipocs_core.adapters.servicebus import ServiceBusMessageBus
from genaipocs_core.adapters.sqs import SqsMessageBus, queue_name
from genaipocs_core.application.telemetry.messaging import TracedMessageBus
from genaipocs_core.config import GcpSettings, KafkaSettings, PubSubSettings, get_settings
from genaipocs_core.ports import Message, MessageBusPort, PermanentMessageError

if TYPE_CHECKING:
    from mypy_boto3_sqs import SQSClient

pytestmark = pytest.mark.integration

TIMEOUT_S = 30
MAX_DELIVERIES = 3
# Pub/Sub no admite un dead-letter policy con menos de 5 entregas.
PUBSUB_MAX_DELIVERIES = 5
PUBSUB_EMULATOR = get_settings().pubsub.emulator_host or "127.0.0.1:8085"
SQS_ENDPOINT = get_settings().sqs.endpoint_url or "http://127.0.0.1:9324"
SERVICE_BUS_EMULATOR = (
    "Endpoint=sb://127.0.0.1:5673;SharedAccessKeyName=RootManageSharedAccessKey;"
    "SharedAccessKey=SAS_KEY_VALUE;UseDevelopmentEmulator=true;"
)
# Declarada en infra/local/servicebus/config.json con MaxDeliveryCount = 3.
SERVICE_BUS_QUEUE = "it.servicebus"
# Declarados en infra/local/eventhubs/config.json (el cliente Kafka no crea temas en Event Hubs).
KAFKA_TOPIC = "it.kafka"


@dataclass
class Broker:
    bus: MessageBusPort
    topic: str
    # Espera el primer mensaje de la DLQ y devuelve su id.
    dead_letter_id: Callable[[], Awaitable[str]]
    max_deliveries: int = MAX_DELIVERIES


def _require(host: str, port: int, name: str) -> None:
    try:
        socket.create_connection((host, port), timeout=0.5).close()
    except OSError:
        pytest.skip(f"{name} no está arrancado en {host}:{port}")


@pytest.fixture(params=["rabbitmq", "sqs", "sqs-emulator", "servicebus", "pubsub", "kafka"])
async def broker(request: pytest.FixtureRequest) -> AsyncIterator[Broker]:
    if request.param == "sqs-emulator":
        # El mismo contrato contra el AWS Emulator oficial, junto a ElasticMQ (G→13.2).
        client_factory: Callable[[str], Any] = request.getfixturevalue("aws_emulator")
        async for broker in _sqs(client_factory("sqs")):
            yield broker
        return
    factories = {
        "rabbitmq": _rabbitmq,
        "sqs": _elasticmq,
        "servicebus": _servicebus,
        "pubsub": _pubsub,
        "kafka": _kafka,
    }
    async for broker in factories[request.param]():
        yield broker


async def _rabbitmq() -> AsyncIterator[Broker]:
    settings = get_settings().rabbitmq
    _require(settings.host, settings.port, "RabbitMQ")
    topic = f"it.{uuid.uuid4().hex[:12]}"
    bus = await RabbitMQMessageBus.connect(
        settings, max_deliveries=MAX_DELIVERIES, retry_delay_ms=50
    )

    async def dead_letter_id() -> str:
        connection = await aio_pika.connect(settings.url())
        async with connection:
            queue = await (await connection.channel()).get_queue(f"{topic}.dlq")
            async with queue.iterator() as messages:
                async for message in messages:
                    await message.ack()
                    return message.message_id or ""
        raise AssertionError("DLQ cerrada sin mensajes")

    yield Broker(bus, topic, dead_letter_id)
    await bus.close()
    connection = await aio_pika.connect(settings.url())
    async with connection:
        channel = await connection.channel()
        for name in (topic, f"{topic}.dlq"):
            await channel.queue_delete(name)


async def _elasticmq() -> AsyncIterator[Broker]:
    endpoint = urlparse(SQS_ENDPOINT)
    _require(endpoint.hostname or "127.0.0.1", endpoint.port or 9324, "ElasticMQ")
    client = boto3.client(
        "sqs",
        endpoint_url=SQS_ENDPOINT,
        region_name="eu-west-1",
        aws_access_key_id="local",
        aws_secret_access_key="local",
    )
    async for broker in _sqs(client):
        yield broker


async def _sqs(client: SQSClient) -> AsyncIterator[Broker]:
    topic = f"it.{uuid.uuid4().hex[:12]}"
    # El test hace de "Terraform": crea la cola con su DLQ y redrive policy.
    dlq_url = client.create_queue(QueueName=f"{queue_name(topic)}-dlq")["QueueUrl"]
    dlq_arn = client.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=["QueueArn"])[
        "Attributes"
    ]["QueueArn"]
    url = client.create_queue(
        QueueName=queue_name(topic),
        Attributes={
            "VisibilityTimeout": "1",
            "RedrivePolicy": json.dumps(
                {"deadLetterTargetArn": dlq_arn, "maxReceiveCount": str(MAX_DELIVERIES)}
            ),
        },
    )["QueueUrl"]
    bus = SqsMessageBus(client, wait_time_s=1, retry_delay_s=1)

    async def dead_letter_id() -> str:
        while True:
            response = await asyncio.to_thread(
                client.receive_message,
                QueueUrl=dlq_url,
                WaitTimeSeconds=1,
                MessageAttributeNames=["All"],
            )
            for raw in response.get("Messages", []):
                return raw.get("MessageAttributes", {})["message_id"].get("StringValue", "")

    yield Broker(bus, topic, dead_letter_id)
    await bus.close()
    for queue_url in (url, dlq_url):
        client.delete_queue(QueueUrl=queue_url)


async def _servicebus() -> AsyncIterator[Broker]:
    _require("127.0.0.1", 5673, "Emulador de Service Bus")
    connection = get_settings().service_bus.connection_string
    conn_str = connection.get_secret_value() if connection else SERVICE_BUS_EMULATOR
    admin = ServiceBusClient.from_connection_string(conn_str)
    # La cola es fija (el emulador no permite crearlas desde Python): se vacía antes.
    for sub_queue in (None, ServiceBusSubQueue.DEAD_LETTER):
        async with admin.get_queue_receiver(SERVICE_BUS_QUEUE, sub_queue=sub_queue) as drain:
            while batch := await drain.receive_messages(max_message_count=50, max_wait_time=1):
                for raw in batch:
                    await drain.complete_message(raw)
    bus = ServiceBusMessageBus(ServiceBusClient.from_connection_string(conn_str), max_wait_s=1)

    async def dead_letter_id() -> str:
        async with admin.get_queue_receiver(
            SERVICE_BUS_QUEUE, sub_queue=ServiceBusSubQueue.DEAD_LETTER
        ) as dlq:
            while True:
                for raw in await dlq.receive_messages(max_wait_time=1):
                    await dlq.complete_message(raw)
                    return str(raw.message_id)

    yield Broker(bus, SERVICE_BUS_QUEUE, dead_letter_id)
    await bus.close()
    await admin.close()


async def _pubsub() -> AsyncIterator[Broker]:
    host, _, port = PUBSUB_EMULATOR.rpartition(":")
    _require(host, int(port), "Emulador de Pub/Sub")
    # Settings explícitos (herméticos): con el emulador, el adaptador declara tema, suscripción
    # y dead-letter topic, igual que pubsub.tf en la nube.
    settings = PubSubSettings(
        emulator_host=PUBSUB_EMULATOR, max_delivery_attempts=PUBSUB_MAX_DELIVERIES
    )
    bus = PubSubMessageBus.from_settings(settings, GcpSettings(), project=LOCAL_PROJECT)
    topic = f"it.{uuid.uuid4().hex[:12]}"
    channel = grpc.aio.insecure_channel(PUBSUB_EMULATOR)
    publisher = PublisherAsyncClient(transport=PublisherGrpcAsyncIOTransport(channel=channel))
    subscriber = SubscriberAsyncClient(transport=SubscriberGrpcAsyncIOTransport(channel=channel))
    dead_letter_subscription = subscription_path(LOCAL_PROJECT, topic, "dlq")

    async def dead_letter_id() -> str:
        while True:
            try:
                response = await subscriber.pull(
                    subscription=dead_letter_subscription, max_messages=1, timeout=2
                )
            except google_exceptions.DeadlineExceeded:
                continue
            for raw in response.received_messages:
                return raw.message.attributes["message_id"]

    yield Broker(bus, topic, dead_letter_id, max_deliveries=PUBSUB_MAX_DELIVERIES)
    await bus.close()
    for suffix in (settings.subscription_suffix, "dlq"):
        await subscriber.delete_subscription(
            subscription=subscription_path(LOCAL_PROJECT, topic, suffix)
        )
    for name in (topic, f"{topic}.dlq"):
        await publisher.delete_topic(topic=topic_path(LOCAL_PROJECT, name))
    await channel.close()


def _kafka_ends(config: dict[str, Any], topic: str) -> list[TopicPartition]:
    """El final de cada partición del tema: lo anterior es de otras ejecuciones (temas fijos)."""
    probe = Consumer(config | {"group.id": f"it-probe-{uuid.uuid4().hex[:8]}"})
    try:
        partitions = probe.list_topics(topic, timeout=10).topics[topic].partitions
        return [
            TopicPartition(topic, p, probe.get_watermark_offsets(TopicPartition(topic, p), 10)[1])
            for p in partitions
        ]
    finally:
        probe.close()


async def _kafka() -> AsyncIterator[Broker]:
    settings = KafkaSettings.model_validate(get_settings().kafka.model_dump())
    host, _, port = settings.bootstrap_servers.partition(":")
    _require(host, int(port or 9092), "Emulador de Event Hubs (Kafka)")
    config = client_config(settings)
    group = f"it-{uuid.uuid4().hex[:12]}"
    # Grupo nuevo situado al final del tema: empieza en `earliest` como en producción, pero sin
    # releer los mensajes de ejecuciones anteriores.
    positioner = Consumer(config | {"group.id": group, "enable.auto.commit": False})
    positioner.commit(offsets=_kafka_ends(config, KAFKA_TOPIC), asynchronous=False)
    positioner.close()
    dead_letters = _kafka_ends(config, dead_letter_topic(KAFKA_TOPIC))
    bus = KafkaMessageBus(
        config,
        consumer_group=group,
        max_deliveries=MAX_DELIVERIES,
        retry_delay_ms=50,
        poll_timeout_s=0.5,
    )

    async def dead_letter_id() -> str:
        reader = Consumer(config | {"group.id": f"{group}-dlq", "enable.auto.commit": False})
        reader.assign(dead_letters)
        try:
            while True:
                raw = await asyncio.to_thread(reader.poll, 1.0)
                if raw is not None and raw.error() is None:
                    return decode_headers(raw)["message_id"]
        finally:
            reader.close()

    yield Broker(bus, KAFKA_TOPIC, dead_letter_id)
    await bus.close()


async def test_delivers_and_acks(broker: Broker) -> None:
    received: asyncio.Queue[Message] = asyncio.Queue()

    async def handler(message: Message) -> None:
        await received.put(message)

    await broker.bus.subscribe(broker.topic, handler)
    sent = await broker.bus.publish(broker.topic, {"document_id": "faq-madrid-es"})

    got = await asyncio.wait_for(received.get(), TIMEOUT_S)
    assert (got.id, dict(got.payload), got.delivery_count) == (sent.id, dict(sent.payload), 1)


async def test_trace_context_travels_outside_the_body(broker: Broker) -> None:
    """Fase 11.3: `traceparent` en las cabeceras del broker, no en el JSON del mensaje."""
    received: asyncio.Queue[Message] = asyncio.Queue()
    traceparent = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"

    async def handler(message: Message) -> None:
        await received.put(message)

    await broker.bus.subscribe(broker.topic, handler)
    await broker.bus.publish(
        broker.topic, {"n": 1}, headers={"traceparent": traceparent, "x-otra": "no viaja"}
    )

    got = await asyncio.wait_for(received.get(), TIMEOUT_S)
    assert dict(got.headers) == {"traceparent": traceparent}
    assert dict(got.payload) == {"n": 1}


async def test_send_and_process_are_one_trace_through_the_real_broker(broker: Broker) -> None:
    """11.G3: lo que en `test_trace_propagation` se prueba con un bus en memoria, aquí con el
    broker de verdad (emulador de Pub/Sub incluido). El envío se hace desde un contexto vacío,
    como otro proceso: la traza solo puede seguir por las cabeceras del mensaje."""
    bus = TracedMessageBus(broker.bus, system="it")
    done = asyncio.Event()

    async def handler(message: Message) -> None:
        done.set()

    with recording_telemetry() as recorded:
        await bus.subscribe(broker.topic, handler)
        await asyncio.create_task(
            bus.publish(broker.topic, {"n": 1}), context=contextvars.Context()
        )
        await asyncio.wait_for(done.wait(), TIMEOUT_S)
        # El span `process` se cierra al volver el handler (después del `done`).
        for _ in range(50):
            if f"process {broker.topic}" in recorded.spans():
                break
            await asyncio.sleep(0.1)

    spans = recorded.spans()
    send, process = spans[f"send {broker.topic}"], spans[f"process {broker.topic}"]
    assert send.context is not None and process.parent is not None
    assert process.context is not None
    assert process.context.trace_id == send.context.trace_id, recorded.tree()
    assert process.parent.span_id == send.context.span_id  # Padre, no link.


async def test_transient_failure_is_retried(broker: Broker) -> None:
    attempts: list[int] = []
    done = asyncio.Event()

    async def flaky(message: Message) -> None:
        attempts.append(message.delivery_count)
        if message.delivery_count < 2:
            raise ConnectionError("pasajero")
        done.set()

    await broker.bus.subscribe(broker.topic, flaky)
    await broker.bus.publish(broker.topic, {})

    await asyncio.wait_for(done.wait(), TIMEOUT_S)
    assert attempts == [1, 2]


async def test_exhausted_retries_end_in_dlq(broker: Broker) -> None:
    attempts: list[int] = []

    async def broken(message: Message) -> None:
        attempts.append(message.delivery_count)
        raise ConnectionError("siempre falla")

    await broker.bus.subscribe(broker.topic, broken)
    sent = await broker.bus.publish(broker.topic, {"k": 1})

    assert await asyncio.wait_for(broker.dead_letter_id(), TIMEOUT_S) == sent.id
    assert attempts == list(range(1, broker.max_deliveries + 1))


async def test_permanent_error_goes_straight_to_dlq(broker: Broker) -> None:
    attempts: list[int] = []

    async def rejecting(message: Message) -> None:
        attempts.append(message.delivery_count)
        raise PermanentMessageError("contrato inválido")

    await broker.bus.subscribe(broker.topic, rejecting)
    sent = await broker.bus.publish(broker.topic, {})

    assert await asyncio.wait_for(broker.dead_letter_id(), TIMEOUT_S) == sent.id
    assert attempts == [1]
