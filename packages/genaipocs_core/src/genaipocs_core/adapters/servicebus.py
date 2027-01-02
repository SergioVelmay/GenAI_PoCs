"""Adaptador Azure Service Bus (`azure-servicebus`, AMQP) del puerto de mensajería.

Diferencias de semántica frente a RabbitMQ:
- Las colas (con `MaxDeliveryCount` y su DLQ integrada `<cola>/$deadletterqueue`) las crea la
  infraestructura (Bicep/Terraform en Azure, config.json en el emulador).
- Peek-lock: el mensaje queda bloqueado mientras se procesa. `complete` lo borra,
  `abandon` lo devuelve (cuenta como entrega) y `dead_letter` lo manda a la DLQ con motivo.
- `abandon` reintenta al momento, sin retardo: para backoff hay que programar una copia
  (`scheduled_enqueue_time`) o diferir el mensaje (`defer`).
- En la nube se autentica con Entra ID (Managed Identity), sin connection strings.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Self

from azure.servicebus import ServiceBusMessage, ServiceBusReceivedMessage
from azure.servicebus.aio import ServiceBusClient, ServiceBusReceiver, ServiceBusSender

from genaipocs_core.adapters.listeners import Listeners, isolated
from genaipocs_core.config import ServiceBusSettings
from genaipocs_core.ports import Message, MessageHandler, PermanentMessageError
from genaipocs_core.ports.messaging import propagated_headers

logger = logging.getLogger(__name__)


class ServiceBusMessageBus:
    def __init__(
        self,
        client: ServiceBusClient,
        *,
        prefetch: int = 8,
        max_wait_s: int = 5,
        owned_credential: Any = None,
    ) -> None:
        self._client = client
        # La credencial asíncrona abre su propia sesión HTTP: quien la crea, la cierra.
        self._owned_credential = owned_credential
        self._prefetch = prefetch
        self._max_wait_s = max_wait_s
        self._senders: dict[str, ServiceBusSender] = {}
        self._receivers: list[ServiceBusReceiver] = []
        self._listeners = Listeners()

    @classmethod
    def from_settings(cls, settings: ServiceBusSettings, *, prefetch: int = 8) -> Self:
        if settings.connection_string is not None:
            client = ServiceBusClient.from_connection_string(
                settings.connection_string.get_secret_value()
            )
            return cls(client, prefetch=prefetch, max_wait_s=settings.max_wait_s)
        if not settings.fully_qualified_namespace:
            raise ValueError(
                "Falta SERVICE_BUS__FULLY_QUALIFIED_NAMESPACE (o la connection string local)."
            )
        from azure.identity.aio import DefaultAzureCredential

        credential = DefaultAzureCredential()
        return cls(
            ServiceBusClient(settings.fully_qualified_namespace, credential),
            prefetch=prefetch,
            max_wait_s=settings.max_wait_s,
            owned_credential=credential,
        )

    async def publish(
        self,
        topic: str,
        payload: Mapping[str, Any],
        *,
        headers: Mapping[str, str] | None = None,
    ) -> Message:
        message = Message(topic=topic, payload=payload, headers=propagated_headers(headers))
        if topic not in self._senders:
            # Un sender es un enlace AMQP: se reutiliza en vez de abrir uno por mensaje.
            self._senders[topic] = self._client.get_queue_sender(topic)
        # Contexto de traza en las propiedades de aplicación (la convención W3C sobre AMQP).
        properties: dict[str | bytes, Any] = {"published_at": message.published_at.isoformat()}
        properties.update(message.headers)
        await self._senders[topic].send_messages(
            ServiceBusMessage(
                json.dumps(dict(payload), ensure_ascii=False),
                message_id=message.id,
                content_type="application/json",
                subject=topic,
                application_properties=properties,
            )
        )
        return message

    async def subscribe(self, topic: str, handler: MessageHandler) -> None:
        receiver = self._client.get_queue_receiver(topic, prefetch_count=self._prefetch)
        self._receivers.append(receiver)
        self._listeners.start(topic, self._consume(topic, receiver, handler))

    async def watch(self) -> None:
        await self._listeners.watch()

    async def close(self) -> None:
        await self._listeners.close()
        for handle in [*self._receivers, *self._senders.values()]:
            await handle.close()
        await self._client.close()
        if self._owned_credential is not None:
            await self._owned_credential.close()

    async def _consume(
        self, topic: str, receiver: ServiceBusReceiver, handler: MessageHandler
    ) -> None:
        while True:
            batch = await receiver.receive_messages(
                max_message_count=self._prefetch, max_wait_time=self._max_wait_s
            )
            await asyncio.gather(
                *(
                    isolated(topic, m.message_id, self._handle(topic, receiver, m, handler))
                    for m in batch
                )
            )

    async def _handle(
        self,
        topic: str,
        receiver: ServiceBusReceiver,
        raw: ServiceBusReceivedMessage,
        handler: MessageHandler,
    ) -> None:
        # delivery_count cuenta las entregas previas: vale 0 en la primera.
        attempt = (raw.delivery_count or 0) + 1
        message_id = str(raw.message_id or "")
        try:
            payload = json.loads(b"".join(raw.body))
        except ValueError as exc:
            await self._dead_letter(receiver, raw, exc)
            return
        if not isinstance(payload, dict):
            await self._dead_letter(receiver, raw, "no es un objeto JSON")
            return
        # AMQP devuelve claves y valores como bytes o str según el cliente: se normalizan.
        properties = {
            (k.decode() if isinstance(k, bytes) else str(k)): (
                v.decode() if isinstance(v, bytes) else v
            )
            for k, v in (raw.application_properties or {}).items()
        }
        published = properties.get("published_at")
        try:
            await handler(
                Message(
                    topic=topic,
                    payload=payload,
                    id=message_id,
                    published_at=datetime.fromisoformat(published)
                    if isinstance(published, str)
                    else datetime.now(UTC),
                    delivery_count=attempt,
                    headers=propagated_headers(properties),
                )
            )
        except PermanentMessageError as exc:
            await self._dead_letter(receiver, raw, exc)
        except Exception:
            logger.exception("Fallo transitorio en %s (entrega %d)", message_id, attempt)
            # Al llegar a MaxDeliveryCount, Service Bus lo mueve solo a la DLQ.
            await receiver.abandon_message(raw)
        else:
            await receiver.complete_message(raw)

    async def _dead_letter(
        self, receiver: ServiceBusReceiver, raw: ServiceBusReceivedMessage, reason: object
    ) -> None:
        logger.error("Mensaje %s irrecuperable, a la DLQ: %s", raw.message_id, reason)
        await receiver.dead_letter_message(
            raw, reason="PermanentMessageError", error_description=str(reason)[:1024]
        )
