"""E2E de "documento publicado" en AWS (3.P4) contra el AWS Emulator, sin coste.

    docker compose --profile aws up -d
    uv run pytest -m integration services/indexer/tests/test_storage_events_emulator.py

Lo mismo que creará el Terraform de la 3.P5: bucket con notificaciones a EventBridge, regla
`Object Created/Deleted` → cola SQS con su DLQ. El partner sube y borra un fichero y el worker
real (`SqsMessageBus` + `IndexingHandler` + origen S3) deja el índice como el bucket, sin que
nadie publique un comando.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from genaipocs_core.adapters.document_parsers import LocalDocumentParser
from genaipocs_core.adapters.document_sources import S3DocumentSource
from genaipocs_core.adapters.memory import (
    HashingEmbedding,
    InMemoryIngestionLedger,
    InMemoryVectorStore,
)
from genaipocs_core.adapters.sqs import SqsMessageBus
from genaipocs_core.application.ingestion import (
    DocumentIndexer,
    DocumentLoader,
    SentenceChunker,
    encode_metadata,
)
from indexer.handler import IndexingHandler

pytestmark = pytest.mark.integration

DOCUMENTS = Path(__file__).resolve().parents[3] / "data" / "documents"
KEY = "faq/faq-accessibility-en.md"
DOCUMENT_ID = "faq-accessibility-en"


@dataclass
class Pipeline:
    s3: Any
    sqs: Any
    bucket: str
    topic: str
    dlq_url: str


@pytest.fixture
def pipeline(aws_emulator: Callable[[str], Any]) -> Iterator[Pipeline]:
    s3, sqs, events = aws_emulator("s3"), aws_emulator("sqs"), aws_emulator("events")
    suffix = uuid.uuid4().hex[:10]
    bucket, topic, rule = f"it-docs-{suffix}", f"it-documents-{suffix}", f"it-published-{suffix}"
    s3.create_bucket(Bucket=bucket, CreateBucketConfiguration={"LocationConstraint": "eu-west-1"})
    s3.put_bucket_notification_configuration(
        Bucket=bucket, NotificationConfiguration={"EventBridgeConfiguration": {}}
    )
    dlq_url = sqs.create_queue(QueueName=f"{topic}-dlq")["QueueUrl"]
    dlq_arn = _arn(sqs, dlq_url)
    url = sqs.create_queue(
        QueueName=topic,
        Attributes={
            "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": "3"})
        },
    )["QueueUrl"]
    arn = _arn(sqs, url)
    sqs.set_queue_attributes(
        QueueUrl=url,
        Attributes={
            "Policy": json.dumps(
                {
                    "Version": "2012-10-17",
                    "Statement": [
                        {
                            "Effect": "Allow",
                            "Principal": {"Service": "events.amazonaws.com"},
                            "Action": "sqs:SendMessage",
                            "Resource": arn,
                        }
                    ],
                }
            )
        },
    )
    events.put_rule(
        Name=rule,
        EventPattern=json.dumps(
            {
                "source": ["aws.s3"],
                "detail-type": ["Object Created", "Object Deleted"],
                "detail": {"bucket": {"name": [bucket]}},
            }
        ),
    )
    events.put_targets(Rule=rule, Targets=[{"Id": "documents", "Arn": arn}])
    yield Pipeline(s3, sqs, bucket, topic, dlq_url)
    events.remove_targets(Rule=rule, Ids=["documents"])
    events.delete_rule(Name=rule)
    for queue in (url, dlq_url):
        sqs.delete_queue(QueueUrl=queue)
    for item in s3.list_objects_v2(Bucket=bucket).get("Contents", []):
        s3.delete_object(Bucket=bucket, Key=item["Key"])
    s3.delete_bucket(Bucket=bucket)


def _arn(sqs: Any, url: str) -> str:
    attributes = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])
    return str(attributes["Attributes"]["QueueArn"])


async def _until(condition: Callable[[], Any], attempts: int = 100) -> None:
    """Espera a que el worker procese el aviso (hasta ~20 s: EventBridge y SQS son asíncronos)."""
    for _ in range(attempts):
        if await condition():
            return
        await asyncio.sleep(0.2)
    raise TimeoutError("El worker no procesó el aviso de S3.")


async def test_publishing_and_deleting_in_s3_drives_the_index(pipeline: Pipeline) -> None:
    ledger = InMemoryIngestionLedger()
    indexer = DocumentIndexer(
        index_name="knowledge",
        chunker=SentenceChunker(max_words=40, overlap_words=0),
        embeddings=HashingEmbedding(64),
        store=InMemoryVectorStore(),
        ledger=ledger,
        pipeline_version="test",
    )
    loader = DocumentLoader(S3DocumentSource(pipeline.s3, pipeline.bucket), LocalDocumentParser())
    bus = SqsMessageBus(pipeline.sqs, wait_time_s=1)
    await bus.subscribe(pipeline.topic, IndexingHandler(indexer, loader))

    async def indexed() -> bool:
        return await ledger.get("knowledge", DOCUMENT_ID) is not None

    async def removed() -> bool:
        return not await indexed()

    try:
        # Lo que hace el partner: subir el fichero con sus metadatos y, más tarde, borrarlo.
        pipeline.s3.put_object(
            Bucket=pipeline.bucket,
            Key=KEY,
            Body=(DOCUMENTS / KEY).read_bytes(),
            ContentType="text/markdown",
            Metadata=encode_metadata({"language": "en", "acl": "public"}),
        )
        await _until(indexed)
        entry = await ledger.get("knowledge", DOCUMENT_ID)

        pipeline.s3.delete_object(Bucket=pipeline.bucket, Key=KEY)
        await _until(removed)
    finally:
        await bus.close()

    assert entry is not None and entry.chunk_ids
    dead = pipeline.sqs.receive_message(QueueUrl=pipeline.dlq_url, WaitTimeSeconds=0)
    assert dead.get("Messages", []) == []
