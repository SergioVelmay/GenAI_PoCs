"""Adaptador Kafka (3.P6) sin red: configuración del cliente, clave de partición, reintentos y DLQ.

El contrato completo (entrega, traza, reintento y DLQ con el broker de verdad) está en
`tests/integration/test_message_bus_contract.py` contra el emulador de Event Hubs.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import pytest
from pydantic import SecretStr

from genaipocs_core.adapters.kafka import (
    EVENTHUBS_EMULATOR,
    KafkaMessageBus,
    client_config,
    dead_letter_topic,
    decode_headers,
)
from genaipocs_core.config import KafkaSettings
from genaipocs_core.ports import Message, PermanentMessageError


@dataclass
class FakeRaw:
    """Lo que el consumidor lee del log (la parte de `confluent_kafka.Message` que se usa)."""

    value_: bytes | None
    headers_: list[tuple[str, bytes]] = field(default_factory=list)
    key_: bytes | None = b"faq-madrid-es"

    def value(self) -> bytes | None:
        return self.value_

    def key(self) -> bytes | None:
        return self.key_

    def headers(self) -> list[tuple[str, bytes]]:
        return self.headers_

    def partition(self) -> int:
        return 1

    def offset(self) -> int:
        return 42


@dataclass
class FakeProducer:
    """Confirma cada envío al momento, como haría el broker."""

    sent: list[dict[str, Any]] = field(default_factory=list)

    def produce(
        self,
        topic: str,
        value: bytes,
        *,
        key: bytes | None,
        headers: list[tuple[str, bytes]],
        on_delivery: Callable[[Any, Any], None],
    ) -> None:
        self.sent.append({"topic": topic, "value": value, "key": key, "headers": dict(headers)})
        on_delivery(None, None)

    def flush(self, timeout: float) -> int:
        return 0


def _bus(producer: FakeProducer, *, key_field: str = "document_id") -> KafkaMessageBus:
    return KafkaMessageBus(
        {"bootstrap.servers": "127.0.0.1:9092"},
        key_field=key_field,
        max_deliveries=3,
        retry_delay_ms=0,
        producer=producer,  # type: ignore[arg-type]
    )


def _raw(payload: Mapping[str, Any] | bytes, **headers: str) -> FakeRaw:
    value = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return FakeRaw(value, [(name, text.encode()) for name, text in headers.items()])


# ---------- Configuración ----------


def test_the_default_config_is_the_event_hubs_emulator() -> None:
    config = client_config(KafkaSettings())

    assert config == {
        "bootstrap.servers": "127.0.0.1:9092",
        "security.protocol": "SASL_PLAINTEXT",
        "broker.address.family": "v4",
        "sasl.mechanism": "PLAIN",
        "sasl.username": "$ConnectionString",
        "sasl.password": EVENTHUBS_EMULATOR,
    }


def test_a_cloud_endpoint_uses_tls_and_its_own_secret() -> None:
    config = client_config(
        KafkaSettings(
            bootstrap_servers="ehns-genaipocs-dev-swc-001.servicebus.windows.net:9093",
            security_protocol="SASL_SSL",
            sasl_password=SecretStr("Endpoint=sb://ehns..."),
        )
    )

    assert config["security.protocol"] == "SASL_SSL"
    assert config["sasl.password"] == "Endpoint=sb://ehns..."
    assert "broker.address.family" not in config


def test_oauthbearer_carries_a_token_callback_and_no_password() -> None:
    config = client_config(
        KafkaSettings(
            bootstrap_servers="boot-x.kafka-serverless.eu-west-1.amazonaws.com:9098",
            security_protocol="SASL_SSL",
            sasl_mechanism="OAUTHBEARER",
            oauth_provider="aws",
        )
    )

    assert config["sasl.mechanism"] == "OAUTHBEARER" and callable(config["oauth_cb"])
    assert "sasl.password" not in config and "sasl.username" not in config


def test_oauthbearer_without_a_provider_is_a_configuration_error() -> None:
    with pytest.raises(ValueError, match="OAUTH_PROVIDER"):
        client_config(KafkaSettings(security_protocol="SASL_SSL", sasl_mechanism="OAUTHBEARER"))


# ---------- Productor ----------


async def test_publish_keys_by_document_and_carries_metadata_in_headers() -> None:
    producer = FakeProducer()

    sent = await _bus(producer).publish(
        "knowledge.documents",
        {"action": "delete", "document_id": "faq-madrid-es"},
        headers={"traceparent": "00-abc-def-01", "x-otra": "no viaja"},
    )

    (record,) = producer.sent
    assert record["key"] == b"faq-madrid-es"
    assert json.loads(record["value"]) == {"action": "delete", "document_id": "faq-madrid-es"}
    assert record["headers"] == {
        "message_id": sent.id.encode(),
        "published_at": sent.published_at.isoformat().encode(),
        "traceparent": b"00-abc-def-01",
    }


async def test_without_the_key_field_kafka_spreads_the_messages() -> None:
    producer = FakeProducer()

    await _bus(producer).publish("cases", {"case_id": "c-1"})

    assert producer.sent[0]["key"] is None


# ---------- Consumidor: reintentos y DLQ en el cliente ----------


async def test_a_transient_failure_is_retried_in_place_with_the_attempt_number() -> None:
    producer, attempts = FakeProducer(), []

    async def handler(message: Message) -> None:
        attempts.append(message.delivery_count)
        if message.delivery_count < 2:
            raise RuntimeError("Bedrock 429")

    await _bus(producer)._process("t", _raw({"n": 1}, message_id="m-1"), handler)  # type: ignore[arg-type]

    assert attempts == [1, 2] and producer.sent == []


async def test_exhausted_retries_write_to_the_dead_letter_topic_with_its_origin() -> None:
    producer = FakeProducer()

    async def handler(message: Message) -> None:
        raise RuntimeError("sigue fallando")

    raw = _raw({"n": 1}, message_id="m-1", traceparent="00-abc-def-01")
    await _bus(producer)._process("t", raw, handler)  # type: ignore[arg-type]

    (record,) = producer.sent
    assert record["topic"] == dead_letter_topic("t") == "t.dlq"
    assert record["value"] == raw.value() and record["key"] == raw.key()
    assert record["headers"]["message_id"] == b"m-1"
    assert record["headers"]["traceparent"] == b"00-abc-def-01"
    assert record["headers"]["dead_letter_reason"] == b"sigue fallando"
    assert record["headers"]["source"] == b"t/1/42"


async def test_a_permanent_error_goes_straight_to_the_dead_letter_topic() -> None:
    producer, attempts = FakeProducer(), []

    async def handler(message: Message) -> None:
        attempts.append(message.delivery_count)
        raise PermanentMessageError("inválido")

    await _bus(producer)._process("t", _raw({"n": 1}), handler)  # type: ignore[arg-type]

    assert attempts == [1] and producer.sent[0]["topic"] == "t.dlq"


@pytest.mark.parametrize("value", [b"no es json", b"[1, 2]"])
async def test_a_body_that_is_not_a_json_object_is_a_poison_message(value: bytes) -> None:
    producer, calls = FakeProducer(), []

    async def handler(message: Message) -> None:
        calls.append(message)

    await _bus(producer)._process("t", _raw(value), handler)  # type: ignore[arg-type]

    assert calls == [] and producer.sent[0]["topic"] == "t.dlq"


async def test_the_handler_sees_the_published_id_and_only_the_trace_headers() -> None:
    received: list[Message] = []

    async def handler(message: Message) -> None:
        received.append(message)

    raw = _raw({"n": 1}, message_id="m-1", published_at="2026-12-07T10:00:00+00:00", baggage="a=b")
    await _bus(FakeProducer())._process("t", raw, handler)  # type: ignore[arg-type]

    (message,) = received
    assert (message.id, message.delivery_count) == ("m-1", 1)
    assert message.published_at.isoformat() == "2026-12-07T10:00:00+00:00"
    assert dict(message.headers) == {"baggage": "a=b"}


def test_headers_are_decoded_and_the_last_repeated_one_wins() -> None:
    raw = FakeRaw(b"{}", [("a", b"1"), ("a", b"2"), ("b", b"\xc3\xb1")])

    assert decode_headers(raw) == {"a": "2", "b": "ñ"}  # type: ignore[arg-type]
