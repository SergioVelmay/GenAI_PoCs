"""Log tipo Kafka (3.P6): `MessageBusPort` sobre el protocolo Kafka con `confluent-kafka`.

Un solo adaptador para los tres servicios gestionados, que hablan Kafka:

| Azure                     | AWS                 | GCP                          |
|---------------------------|---------------------|------------------------------|
| Event Hubs (endpoint 9093)| MSK (Serverless)    | Managed Service for Kafka    |

**Una cola no es un log.** En RabbitMQ, SQS, Service Bus y Pub/Sub el broker lleva la cuenta de
cada mensaje (entregado, confirmado, reintentado, DLQ). En Kafka el broker solo guarda el log y
cada grupo de consumidores guarda **hasta dónde ha leído** (el *offset* por partición). De ahí
las diferencias que este adaptador resuelve en el cliente:

- **Confirmar = commit del offset**, y solo después del handler (at-least-once): si el worker
  muere antes, el siguiente del grupo relee ese mensaje.
- **Sin reintento ni DLQ en el broker**: se reintenta aquí mismo (`max_deliveries`, con espera
  creciente) y lo que no se puede procesar se escribe en `<tema>.dlq` antes de hacer commit.
  Mientras se reintenta, la partición espera: es el precio del orden.
- **Orden por clave**: el campo `key_field` del mensaje (`document_id`) es la clave; misma clave,
  misma partición y en orden. Dos avisos del mismo documento ya no pueden cruzarse.
- **Relectura (replay)**: un grupo nuevo lee el log desde el principio (`auto.offset.reset =
  earliest`) mientras dure la retención. Las colas no pueden: lo confirmado ya no existe.

Productor y consumidor son los síncronos de `confluent-kafka` en un hilo: `AIOProducer` (2.16) no
admite cabeceras en modo batch, y el contexto de traza viaja en ellas.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Self

from confluent_kafka import Consumer, KafkaError, KafkaException, Producer, TopicPartition
from confluent_kafka import Message as KafkaMessage

from genaipocs_core.adapters.kafka_auth import oauth_callback
from genaipocs_core.adapters.listeners import Listeners
from genaipocs_core.config import KafkaSettings
from genaipocs_core.ports import Message, MessageHandler, PermanentMessageError
from genaipocs_core.ports.messaging import propagated_headers

logger = logging.getLogger(__name__)

# Cadena de conexión del emulador de Event Hubs: pública y fija, como la del de Service Bus.
EVENTHUBS_EMULATOR = (
    "Endpoint=sb://localhost;SharedAccessKeyName=RootManageSharedAccessKey;"
    "SharedAccessKey=SAS_KEY_VALUE;UseDevelopmentEmulator=true;"
)
DELIVERY_TIMEOUT_S = 30.0
# Sin permiso o sin credencial válida no se consume, por mucho que se espere. El resto (un broker
# caído, un reparto de particiones, un topic aún sin crear) lo reintenta librdkafka.
NOT_RETRIABLE = frozenset(
    {
        KafkaError._AUTHENTICATION,
        KafkaError.SASL_AUTHENTICATION_FAILED,
        KafkaError.TOPIC_AUTHORIZATION_FAILED,
        KafkaError.GROUP_AUTHORIZATION_FAILED,
        KafkaError.CLUSTER_AUTHORIZATION_FAILED,
    }
)


def stops_listening(error: KafkaError) -> bool:
    return error.fatal() or error.code() in NOT_RETRIABLE


def dead_letter_topic(topic: str) -> str:
    return f"{topic}.dlq"


def worker_group(topic: str) -> str:
    return f"{topic}.worker"


def client_config(settings: KafkaSettings) -> dict[str, Any]:
    config: dict[str, Any] = {
        "bootstrap.servers": settings.bootstrap_servers,
        "security.protocol": settings.security_protocol,
    }
    if settings.bootstrap_servers.split(":")[0] in {"127.0.0.1", "localhost"}:
        # Solo IPv4: el emulador anuncia `localhost` y el puerto solo está publicado en 127.0.0.1.
        config["broker.address.family"] = "v4"
    if settings.security_protocol != "PLAINTEXT":
        config["sasl.mechanism"] = settings.sasl_mechanism
    if settings.sasl_mechanism == "PLAIN" and settings.security_protocol != "PLAINTEXT":
        password = settings.sasl_password
        config["sasl.username"] = settings.sasl_username
        config["sasl.password"] = password.get_secret_value() if password else EVENTHUBS_EMULATOR
    if settings.sasl_mechanism == "OAUTHBEARER" and settings.security_protocol != "PLAINTEXT":
        # Sin claves (3.P7): el token sale de la identidad del proceso en cada nube.
        config["oauth_cb"] = oauth_callback(settings)
    return config


def log_end(config: Mapping[str, Any], topic: str) -> list[TopicPartition]:
    """El final del log de cada partición (high watermark): hasta ahí hay que leer."""
    probe = Consumer(dict(config) | {"group.id": "genaipocs-log-end", "enable.auto.commit": False})
    try:
        partitions = probe.list_topics(topic, timeout=10).topics[topic].partitions
        return [
            TopicPartition(topic, p, probe.get_watermark_offsets(TopicPartition(topic, p), 10)[1])
            for p in sorted(partitions)
        ]
    finally:
        probe.close()


def lag(config: Mapping[str, Any], group: str, end: list[TopicPartition]) -> int:
    """Mensajes que le faltan al grupo para llegar a `end` (0 = al día)."""
    probe = Consumer(dict(config) | {"group.id": group, "enable.auto.commit": False})
    try:
        committed = {tp.partition: tp.offset for tp in probe.committed(end, timeout=10)}
    finally:
        probe.close()
    # Sin commit, el offset es negativo (OFFSET_INVALID): todo lo de la partición está pendiente.
    return sum(max(0, tp.offset - max(0, committed.get(tp.partition, 0))) for tp in end)


class KafkaMessageBus:
    def __init__(
        self,
        config: Mapping[str, Any],
        *,
        consumer_group: str = "",
        key_field: str = "",
        max_deliveries: int = 5,
        retry_delay_ms: int = 1_000,
        poll_timeout_s: float = 1.0,
        producer: Producer | None = None,
    ) -> None:
        self._config = dict(config)
        self._consumer_group = consumer_group
        self._key_field = key_field
        self._max_deliveries = max(1, max_deliveries)
        self._retry_delay_s = retry_delay_ms / 1000
        self._poll_timeout_s = poll_timeout_s
        # Inyectable para los tests sin red (librdkafka conecta al crear el cliente).
        self._producer = producer if producer is not None else Producer(self._config)
        self._stopping = asyncio.Event()
        self._listeners = Listeners()

    @classmethod
    def from_settings(
        cls, settings: KafkaSettings, *, max_deliveries: int = 5, retry_delay_ms: int = 1_000
    ) -> Self:
        return cls(
            client_config(settings),
            consumer_group=settings.consumer_group,
            key_field=settings.key_field,
            max_deliveries=max_deliveries,
            retry_delay_ms=retry_delay_ms,
        )

    # ---------- Productor ----------

    async def publish(
        self,
        topic: str,
        payload: Mapping[str, Any],
        *,
        headers: Mapping[str, str] | None = None,
    ) -> Message:
        message = Message(topic=topic, payload=payload, headers=propagated_headers(headers))
        key = payload.get(self._key_field) if self._key_field else None
        await self._produce(
            topic,
            json.dumps(dict(payload), ensure_ascii=False).encode(),
            key=str(key).encode() if key is not None else None,
            headers={
                "message_id": message.id,
                "published_at": message.published_at.isoformat(),
                **message.headers,
            },
        )
        return message

    async def _produce(
        self, topic: str, value: bytes, *, key: bytes | None, headers: Mapping[str, str]
    ) -> None:
        """Espera la confirmación del broker: `publish` no vuelve hasta que el log lo tiene."""
        loop = asyncio.get_running_loop()
        delivered: asyncio.Future[None] = loop.create_future()

        def on_delivery(error: KafkaError | None, _: KafkaMessage) -> None:
            loop.call_soon_threadsafe(_settle, delivered, error)

        self._producer.produce(
            topic,
            value,
            key=key,
            headers=[(name, text.encode()) for name, text in headers.items()],
            on_delivery=on_delivery,
        )
        await asyncio.to_thread(self._producer.flush, DELIVERY_TIMEOUT_S)
        await asyncio.wait_for(delivered, DELIVERY_TIMEOUT_S)

    # ---------- Consumidor ----------

    async def subscribe(self, topic: str, handler: MessageHandler) -> None:
        # Los errores de conexión, como una credencial rechazada, no salen por `poll`: librdkafka
        # los entrega aquí, en el mismo hilo que hace `poll`.
        refused: list[KafkaError] = []

        def on_error(error: KafkaError) -> None:
            if stops_listening(error):
                refused.append(error)

        consumer = Consumer(
            self._config
            | {
                "error_cb": on_error,
                "group.id": self._consumer_group or worker_group(topic),
                # El offset se confirma a mano, después del handler (at-least-once).
                "enable.auto.commit": False,
                # Un grupo nuevo empieza por el principio del log: no pierde lo publicado antes.
                "auto.offset.reset": "earliest",
                # Los reintentos ocurren entre dos `poll`: más margen que los 5 min por defecto.
                "max.poll.interval.ms": 600_000,
            }
        )
        consumer.subscribe([topic])
        self._listeners.start(topic, self._consume(topic, consumer, handler, refused))

    async def watch(self) -> None:
        await self._listeners.watch()

    async def close(self) -> None:
        # Cierre ordenado: cada consumidor termina el mensaje en curso, hace commit y sale del
        # grupo (sus particiones pasan a otro worker sin esperar al timeout de sesión).
        self._stopping.set()
        await self._listeners.close(cancel=False)
        await asyncio.to_thread(self._producer.flush, DELIVERY_TIMEOUT_S)

    async def _consume(
        self, topic: str, consumer: Consumer, handler: MessageHandler, refused: list[KafkaError]
    ) -> None:
        try:
            while not self._stopping.is_set():
                raw = await asyncio.to_thread(consumer.poll, self._poll_timeout_s)
                if refused:
                    raise KafkaException(refused[0])
                if raw is None:
                    continue
                if (error := raw.error()) is not None:
                    if stops_listening(error):
                        raise KafkaException(error)
                    logger.warning("Kafka %s: %s", topic, error)
                    continue
                # Uno a uno: el orden de cada partición se respeta también al procesar. Si no se
                # puede escribir en la DLQ, la escucha para sin confirmar: seguir lo perdería.
                await self._process(topic, raw, handler)
                try:
                    await asyncio.to_thread(consumer.commit, message=raw, asynchronous=False)
                except KafkaException as exc:
                    # Reparto de particiones a mitad: el nuevo dueño lo releerá (at-least-once).
                    logger.warning("Commit fallido en %s: %s", topic, exc)
        finally:
            await asyncio.to_thread(consumer.close)

    async def _process(self, topic: str, raw: KafkaMessage, handler: MessageHandler) -> None:
        headers = decode_headers(raw)
        message_id = headers.get("message_id") or f"{raw.partition()}-{raw.offset()}"
        try:
            payload = json.loads(raw.value() or b"")
        except ValueError as exc:
            await self._dead_letter(topic, raw, headers, exc)
            return
        if not isinstance(payload, dict):
            await self._dead_letter(topic, raw, headers, "no es un objeto JSON")
            return
        published = headers.get("published_at")
        for attempt in range(1, self._max_deliveries + 1):
            try:
                # Dentro del `try`: una fecha mal formada acaba en la DLQ, no para la escucha.
                await handler(
                    Message(
                        topic=topic,
                        payload=payload,
                        id=message_id,
                        published_at=datetime.fromisoformat(published)
                        if published
                        else datetime.now(UTC),
                        delivery_count=attempt,
                        headers=propagated_headers(headers),
                    )
                )
                return
            except PermanentMessageError as exc:
                await self._dead_letter(topic, raw, headers, exc)
                return
            except Exception as exc:
                logger.exception("Fallo transitorio en %s (entrega %d)", message_id, attempt)
                if attempt == self._max_deliveries:
                    await self._dead_letter(topic, raw, headers, exc)
                    return
                await asyncio.sleep(self._retry_delay_s * attempt)

    async def _dead_letter(
        self, topic: str, raw: KafkaMessage, headers: Mapping[str, str], reason: object
    ) -> None:
        logger.warning("A la DLQ %s: %s", dead_letter_topic(topic), reason)
        await self._produce(
            dead_letter_topic(topic),
            raw.value() or b"",
            key=raw.key() if isinstance(raw.key(), bytes) else None,
            headers={
                **headers,
                "dead_letter_reason": str(reason)[:1024],
                # Dónde estaba: para reinyectarlo o para buscarlo en el log original.
                "source": f"{topic}/{raw.partition()}/{raw.offset()}",
            },
        )


def decode_headers(raw: KafkaMessage) -> dict[str, str]:
    """Cabeceras como texto (Kafka las guarda en bytes y admite repetidas: gana la última)."""
    decoded: dict[str, str] = {}
    for header in raw.headers() or []:
        if isinstance(header, tuple) and len(header) == 2:  # (nombre, valor)
            name, value = header
            if isinstance(value, bytes):
                decoded[str(name)] = value.decode(errors="replace")
            elif isinstance(value, str):
                decoded[str(name)] = value
    return decoded


def _settle(future: asyncio.Future[None], error: KafkaError | None) -> None:
    if future.done():
        return
    if error is None:
        future.set_result(None)
    else:
        future.set_exception(KafkaException(error))
