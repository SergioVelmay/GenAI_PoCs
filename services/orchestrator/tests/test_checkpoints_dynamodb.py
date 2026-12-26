"""Checkpointer de LangGraph en DynamoDB (13.4), sin red: composición y error sin el extra.

La prueba de verdad (un caso pausado que otra instancia reanuda desde la tabla real) está en
docs/fase-13-aws.md; el test de integración equivalente con PostgreSQL es test_graph_postgres.py.
"""

from __future__ import annotations

import sys

import pytest

from genaipocs_core.config import DynamoDbSettings
from orchestrator.checkpoints import dynamodb_checkpointer


async def test_without_the_aws_extra_the_error_says_how_to_install_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "langgraph_checkpoint_aws", None)  # extra sin instalar
    with pytest.raises(RuntimeError, match="extra `aws`"):
        async with dynamodb_checkpointer(DynamoDbSettings()):
            pass


async def test_saver_uses_the_table_region_and_ttl_of_the_settings() -> None:
    pytest.importorskip("langgraph_checkpoint_aws", reason="extra `aws` del orquestador")
    settings = DynamoDbSettings(
        table_name="checkpoints-test", region="eu-north-1", ttl_seconds=7200
    )

    async with dynamodb_checkpointer(settings) as saver:
        assert saver.table_name == "checkpoints-test"
        assert saver.storage.ttl_seconds == 7200
        assert saver.client.meta.region_name == "eu-north-1"
