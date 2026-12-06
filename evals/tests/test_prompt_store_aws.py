"""Fase 12.P1: publicación de prompts en Bedrock Prompt Management.

Dos niveles:
- Unitario con el `Stubber` de botocore, que valida cada llamada contra el modelo del servicio
  (nombres, patrones y límites): una API inventada no pasaría.
- Integración contra el AWS Emulator oficial (perfil `aws`): crea, actualiza, congela versiones y
  las lee de verdad. El emulador no implementa `DeletePrompt`, así que cada test usa un nombre
  único y no borra nada (el emulador no guarda estado entre arranques).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any

import boto3
import pytest
from botocore.stub import ANY, Stubber

from genaipocs_core.adapters.bedrock_prompts import VARIANT, BedrockPromptStore, metadata_value
from genaipocs_core.application.prompts import Prompt
from rag_evals.llmops.prompts import Entry, apply_publish, plan_publish

MODEL = "eu.anthropic.claude-haiku-4-5-20251001-v1:0"
NOW = datetime(2026, 12, 6, tzinfo=UTC)
PROMPT_ID = "PROMPT1234"
ARN = f"arn:aws:bedrock:eu-west-1:123456789012:prompt/{PROMPT_ID}"
V1 = Prompt("demo-agent", 1, "Demo.", "Eres el agente de demo de Genaipocs, {{cliente}}.\n")


@pytest.fixture
def stubbed() -> Iterator[tuple[Any, Stubber]]:
    client = boto3.client(
        "bedrock-agent",
        region_name="eu-west-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    with Stubber(client) as stubber:
        yield client, stubber
        stubber.assert_no_pending_responses()


def _summary(name: str, version: str, prompt_id: str = PROMPT_ID) -> dict[str, Any]:
    return {
        "name": name,
        "id": prompt_id,
        "arn": ARN,
        "version": version,
        "createdAt": NOW,
        "updatedAt": NOW,
    }


def _list(stubber: Stubber, summaries: list[dict[str, Any]], prompt_id: str | None = None) -> None:
    expected = {"promptIdentifier": prompt_id} if prompt_id else {}
    stubber.add_response("list_prompts", {"promptSummaries": summaries}, expected)


def _prompt(text: str, version: str, git_version: int | None = None) -> dict[str, Any]:
    variant: dict[str, Any] = {
        "name": VARIANT,
        "templateType": "TEXT",
        "templateConfiguration": {"text": {"text": text}},
    }
    if git_version is not None:
        variant["metadata"] = [{"key": "git_version", "value": str(git_version)}]
    return {
        "name": V1.name,
        "id": PROMPT_ID,
        "arn": ARN,
        "version": version,
        "variants": [variant],
        "defaultVariant": VARIANT,
        "createdAt": NOW,
        "updatedAt": NOW,
    }


def test_first_publish_creates_the_prompt_and_freezes_version_1(
    stubbed: tuple[Any, Stubber],
) -> None:
    client, stubber = stubbed
    store = BedrockPromptStore(client, model_id=MODEL)
    _list(stubber, [_summary("otro-prompt", "DRAFT", "OTHER12345")])  # plan: no existe
    _list(stubber, [])  # create: sigue sin existir
    variant = {
        "name": VARIANT,
        "templateType": "TEXT",
        "templateConfiguration": {"text": {"text": V1.text}},
        "modelId": MODEL,
        "metadata": ANY,
    }
    stubber.add_response(
        "create_prompt",
        {k: v for k, v in _prompt(V1.text, "DRAFT").items() if k != "variants"},
        {
            "name": V1.name,
            "description": ANY,
            "variants": [variant],
            "defaultVariant": VARIANT,
        },
    )
    stubber.add_response(
        "create_prompt_version",
        _prompt(V1.text, "1"),
        {"promptIdentifier": PROMPT_ID, "description": "git-v1-abc1234"},
    )

    entries = [Entry("demo", V1)]
    steps = plan_publish(entries, store)
    assert [s.action for s in steps] == ["create"]
    assert apply_publish(entries, steps, store, "abc1234def") == 1


def test_next_versions_update_the_draft_and_freeze_it(stubbed: tuple[Any, Stubber]) -> None:
    client, stubber = stubbed
    store = BedrockPromptStore(client, model_id=MODEL)
    v3 = Prompt(V1.name, 3, "Demo.", "v3\n")
    # Plan: la versión 1 de AWS es la v2 de Git (el almacén se estrenó con Git en la v2).
    _list(stubber, [_summary(V1.name, "DRAFT")])
    _list(stubber, [_summary(V1.name, "1"), _summary(V1.name, "DRAFT")], PROMPT_ID)
    stubber.add_response(
        "get_prompt",
        _prompt("v2\n", "1", git_version=2),
        {"promptIdentifier": PROMPT_ID, "promptVersion": "1"},
    )
    # Publicación: update del borrador y versión nueva (la 2 de AWS, con la v3 de Git).
    _list(stubber, [_summary(V1.name, "DRAFT")])
    stubber.add_response(
        "update_prompt",
        _prompt(v3.text, "DRAFT"),
        {
            "promptIdentifier": PROMPT_ID,
            "name": V1.name,
            "description": ANY,
            "variants": ANY,
            "defaultVariant": VARIANT,
        },
    )
    stubber.add_response(
        "create_prompt_version",
        _prompt(v3.text, "2", git_version=3),
        {"promptIdentifier": PROMPT_ID, "description": "git-v3-abc1234"},
    )

    entries = [Entry("demo", v3)]
    steps = plan_publish(entries, store)
    assert [s.action for s in steps] == ["create"]
    assert apply_publish(entries, steps, store, "abc1234def") == 1


def test_latest_reads_the_git_version_from_the_variant_metadata(
    stubbed: tuple[Any, Stubber],
) -> None:
    client, stubber = stubbed
    _list(stubber, [_summary(V1.name, "DRAFT")])
    _list(stubber, [_summary(V1.name, "DRAFT"), _summary(V1.name, "2")], PROMPT_ID)
    stubber.add_response(
        "get_prompt",
        _prompt("v3\n", "2", git_version=3),
        {"promptIdentifier": PROMPT_ID, "promptVersion": "2"},
    )

    latest = BedrockPromptStore(client, model_id=MODEL).latest(V1.name)

    assert latest is not None
    assert (latest.version, latest.git_version, latest.source_version) == (2, 3, 3)


def test_a_prompt_with_only_a_draft_has_no_published_version(
    stubbed: tuple[Any, Stubber],
) -> None:
    # Quedó así si `create_prompt` fue bien y `create_prompt_version` falló: se vuelve a la v1.
    client, stubber = stubbed
    _list(stubber, [_summary(V1.name, "DRAFT")])
    _list(stubber, [_summary(V1.name, "DRAFT")], PROMPT_ID)

    assert BedrockPromptStore(client, model_id=MODEL).latest(V1.name) is None


def test_two_prompts_with_the_same_name_are_an_error(stubbed: tuple[Any, Stubber]) -> None:
    client, stubber = stubbed
    _list(stubber, [_summary("dup", "DRAFT"), _summary("dup", "DRAFT", "OTHER12345")])

    with pytest.raises(ValueError, match="2 prompts se llaman dup"):
        BedrockPromptStore(client, model_id=MODEL).latest("dup")


def test_metadata_values_only_keep_what_bedrock_accepts() -> None:
    # Regresión: la coma de "production,git-v1" la rechazó el AWS Emulator (botocore no valida
    # patrones, así que el Stubber no lo vio). Lo admitido pasa intacto.
    assert metadata_value("production,git-v1") == "production_git-v1"
    assert metadata_value("production git-v1") == "production git-v1"
    assert metadata_value("booking_agent") == "booking_agent"
    assert len(metadata_value("x" * 2000)) == 1024


@pytest.mark.integration
def test_publish_round_trip_against_the_aws_emulator(aws_emulator: Callable[[str], Any]) -> None:
    store = BedrockPromptStore(aws_emulator("bedrock-agent"), model_id=MODEL)
    name = f"demo-{uuid.uuid4().hex[:8]}"
    # Como los prompts reales: el almacén se estrena con Git ya en la v2.
    v2 = Prompt(name, 2, "Demo.", V1.text)
    v3 = Prompt(name, 3, "Demo.", "Eres el agente de demo, v3.\n")

    for prompt in (v2, v3):
        entries = [Entry("demo", prompt)]
        steps = plan_publish(entries, store)
        assert [s.action for s in steps] == ["create"]
        assert apply_publish(entries, steps, store, "abc1234def") == 1

    latest = store.latest(name)
    assert latest is not None
    assert (latest.version, latest.git_version, latest.text) == (2, 3, v3.text)
    # Volver a publicar no hace nada; otro texto con la misma versión es un conflicto.
    assert [s.action for s in plan_publish([Entry("demo", v3)], store)] == ["up_to_date"]
    changed = Prompt(name, 3, "Demo.", "Otro texto.\n")
    assert [s.action for s in plan_publish([Entry("demo", changed)], store)] == ["conflict"]
