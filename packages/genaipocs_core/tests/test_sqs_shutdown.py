"""Al cerrar el bus de SQS con un mensaje en curso, no se confirma: vuelve a la cola."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from genaipocs_core.adapters.sqs import SqsMessageBus
from genaipocs_core.ports import Message

QUEUE, DLQ = "https://sqs.local/support-emails", "https://sqs.local/support-emails-dlq"


class FakeSqs:
    """Una cola con un mensaje. Apunta todo lo que podría confirmarlo, moverlo o devolverlo."""

    def __init__(self) -> None:
        self.pending = [{"MessageId": "m1", "ReceiptHandle": "r1", "Body": json.dumps({"n": 1})}]
        self.settled: list[str] = []

    def get_queue_url(self, **request: str) -> dict[str, str]:
        return {"QueueUrl": DLQ if request["QueueName"].endswith("-dlq") else QUEUE}

    def get_queue_attributes(self, **_: Any) -> dict[str, Any]:
        policy = {"deadLetterTargetArn": "arn:aws:sqs:eu-north-1:000000000000:support-emails-dlq"}
        return {"Attributes": {"RedrivePolicy": json.dumps(policy)}}

    def receive_message(self, **_: Any) -> dict[str, Any]:
        time.sleep(0.01)
        batch, self.pending = self.pending, []
        return {"Messages": batch}

    def delete_message(self, **_: Any) -> None:
        self.settled.append("delete")

    def send_message(self, **_: Any) -> None:
        self.settled.append("send")

    def change_message_visibility(self, **_: Any) -> None:
        self.settled.append("visibility")


async def test_a_message_in_progress_is_not_confirmed_on_close() -> None:
    client, started, finished = FakeSqs(), asyncio.Event(), []
    bus = SqsMessageBus(client)  # type: ignore[arg-type]

    async def handler(message: Message) -> None:
        started.set()
        await asyncio.sleep(60)
        finished.append(message.id)

    await bus.subscribe("support.emails", handler)
    async with asyncio.timeout(5):
        await started.wait()
        await bus.close()

    assert not finished
    assert client.settled == []


async def test_a_finished_message_is_confirmed_once() -> None:
    client = FakeSqs()
    bus = SqsMessageBus(client)  # type: ignore[arg-type]

    async def handler(message: Message) -> None:
        return None

    await bus.subscribe("support.emails", handler)
    await asyncio.sleep(0.2)
    await bus.close()

    assert client.settled == ["delete"]
