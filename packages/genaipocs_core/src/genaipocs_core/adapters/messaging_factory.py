"""Elige el broker: el mismo productor y los mismos workers funcionan sobre los cuatro.

Lo comparten el indexer (fase 3) y el flujo asíncrono de casos (fase 9.6).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from genaipocs_core.application.telemetry.messaging import TracedMessageBus
from genaipocs_core.config import Settings
from genaipocs_core.ports import MessageBusPort

type Broker = Literal["rabbitmq", "sqs", "servicebus", "pubsub", "kafka"]
# Valores bien conocidos de `messaging.system` en la convención de OTel.
MESSAGING_SYSTEMS: dict[Broker, str] = {
    "rabbitmq": "rabbitmq",
    "sqs": "aws_sqs",
    "servicebus": "servicebus",
    "pubsub": "gcp_pubsub",
    "kafka": "kafka",
}


@asynccontextmanager
async def open_message_bus(
    settings: Settings,
    broker: Broker,
    *,
    prefetch: int = 8,
    max_deliveries: int = 5,
    retry_delay_ms: int = 1_000,
) -> AsyncIterator[MessageBusPort]:
    """`max_deliveries` y el retardo solo aplican a RabbitMQ y Kafka (reintentos en el cliente): en
    SQS, Service Bus y Pub/Sub los fija la infraestructura (redrive policy / MaxDeliveryCount /
    dead-letter y retry policy)."""
    bus: MessageBusPort
    match broker:
        case "rabbitmq":
            from genaipocs_core.adapters.rabbitmq import RabbitMQMessageBus

            bus = await RabbitMQMessageBus.connect(
                settings.rabbitmq,
                prefetch=prefetch,
                max_deliveries=max_deliveries,
                retry_delay_ms=retry_delay_ms,
            )
        case "sqs":
            from genaipocs_core.adapters.sqs import SqsMessageBus

            bus = SqsMessageBus.from_settings(
                settings.sqs, batch_size=prefetch, retry_delay_s=max(1, retry_delay_ms // 1000)
            )
        case "servicebus":
            from genaipocs_core.adapters.servicebus import ServiceBusMessageBus

            bus = ServiceBusMessageBus.from_settings(settings.service_bus, prefetch=prefetch)
        case "pubsub":
            from genaipocs_core.adapters.pubsub import PubSubMessageBus

            bus = PubSubMessageBus.from_settings(
                settings.pubsub,
                settings.gcp,
                project=settings.pubsub_project(),
                max_messages=prefetch,
            )
        case "kafka":
            from genaipocs_core.adapters.kafka import KafkaMessageBus

            bus = KafkaMessageBus.from_settings(
                settings.kafka, max_deliveries=max_deliveries, retry_delay_ms=retry_delay_ms
            )
    # Fase 11.3: la traza viaja con el mensaje. Sin telemetría configurada no hace nada.
    traced = TracedMessageBus(bus, system=MESSAGING_SYSTEMS[broker])
    try:
        yield traced
    finally:
        await traced.close()
