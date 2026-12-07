"""Temas de MSK Serverless (3.P7): qué crea `scripts/provision_kafka_topics.py`, sin red."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "provision_kafka_topics.py"


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("provision_kafka_topics", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # Las dataclass lo necesitan registrado.
    spec.loader.exec_module(module)
    return module


def test_the_indexer_gets_its_topic_and_a_single_partition_dlq() -> None:
    script = _script()

    specs = script.indexer_topics("knowledge.documents", 2)

    assert [(s.name, s.partitions) for s in specs] == [
        ("knowledge.documents", 2),
        ("knowledge.documents.dlq", 1),
    ]


def test_only_missing_topics_are_created() -> None:
    script = _script()
    specs = script.indexer_topics("knowledge.documents", 2)

    assert script.missing(specs, {"knowledge.documents", "otro"}) == [specs[1]]
    assert script.missing(specs, {"knowledge.documents", "knowledge.documents.dlq"}) == []


def test_retention_allows_a_week_of_replay() -> None:
    assert _script().RETENTION_MS == 604_800_000
