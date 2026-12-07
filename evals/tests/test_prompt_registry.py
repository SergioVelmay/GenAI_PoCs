"""Fase 12.6: candado de versiones de prompts y publicación en Langfuse (almacén falso)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from genaipocs_core.application.prompts import Prompt
from genaipocs_core.ports.prompts import PublishedPrompt, git_version_of, version_name
from orchestrator.prompts import PROMPTS as ORCHESTRATOR
from rag_evals.llmops.prompts import (
    LOCKABLE,
    Entry,
    apply_publish,
    catalog_dirs,
    check,
    discover,
    load_lock,
    lock,
    lock_data,
    plan_publish,
    prompt_dirs,
)

PROMPT = Prompt("demo-agent", 2, "Demo.", "Eres el agente de demo de Genaipocs.\n")


class FakeStore:
    def __init__(self, published: Mapping[str, PublishedPrompt] | None = None) -> None:
        self.published = dict(published or {})
        self.created: list[tuple[str, int, list[str], dict[str, object]]] = []

    def latest(self, name: str) -> PublishedPrompt | None:
        return self.published.get(name)

    def create(
        self,
        name: str,
        text: str,
        *,
        labels: Sequence[str],
        config: Mapping[str, object],
        commit_message: str,
    ) -> int:
        version = (self.published[name].version if name in self.published else 0) + 1
        git_version = config["git_version"]
        assert isinstance(git_version, int)
        self.published[name] = PublishedPrompt(name, version, text, git_version)
        self.created.append((name, version, list(labels), dict(config)))
        return version


def test_every_prompt_folder_is_a_catalog_and_the_lock_is_up_to_date() -> None:
    assert prompt_dirs() == catalog_dirs()
    entries = discover()
    assert len(entries) >= 19
    assert check(entries, load_lock()) == []


def test_the_shared_case_rules_are_included_verbatim() -> None:
    rules = ORCHESTRATOR.get("case-rules").text
    for name in ("refunds-specialist", "knowledge-specialist"):
        assert rules in ORCHESTRATOR.get(name).text
        assert "{{>" not in ORCHESTRATOR.get(name).text


def _locked(prompt: Prompt = PROMPT) -> dict[str, dict[str, object]]:
    return lock_data([Entry("demo", prompt)])


@pytest.mark.parametrize(
    ("now", "fragment"),
    [
        (replace(PROMPT, text="Otro texto.\n"), "cambia sin subir la versión"),
        (replace(PROMPT, version=1), "la versión baja"),
        (replace(PROMPT, version=3), "sin cambiar el texto"),
        (replace(PROMPT, version=3, text="Otro texto.\n"), "sin candado"),
    ],
)
def test_the_lock_catches_every_kind_of_drift(now: Prompt, fragment: str) -> None:
    [problem] = check([Entry("demo", now)], _locked())
    assert fragment in problem


def test_new_deleted_and_moved_prompts_need_a_new_lock() -> None:
    other = Prompt("other-agent", 1, "", "x")
    problems = check([Entry("demo", other)], _locked())
    assert len(problems) == 2 and all(p.endswith(LOCKABLE) for p in problems)
    [moved] = check([Entry("otro_paquete", PROMPT)], _locked())
    assert moved.endswith(LOCKABLE)


def test_lock_refuses_to_absorb_a_silent_change(tmp_path: Path) -> None:
    path = tmp_path / "prompts.lock.json"
    assert lock([Entry("demo", PROMPT)], path) == []
    silent = replace(PROMPT, text="Cambio sin versión.\n")

    assert lock([Entry("demo", silent)], path)
    assert load_lock(path) == _locked()  # El candado no se ha tocado.
    bumped = replace(silent, version=3)
    assert lock([Entry("demo", bumped)], path) == []
    assert load_lock(path)["demo-agent"]["version"] == 3


def test_publish_creates_the_next_version_and_records_the_git_one() -> None:
    # Publicada antes de guardar la versión de Git: su número del almacén hace de versión de Git.
    store = FakeStore({"demo-agent": PublishedPrompt("demo-agent", 1, "v1\n")})
    fragment = Prompt("demo-rules", 1, "", "reglas", fragment=True)
    entries = [Entry("demo", PROMPT), Entry("demo", fragment)]

    steps = plan_publish(entries, store)

    assert [(s.name, s.action) for s in steps] == [("demo-agent", "create")]
    assert apply_publish(entries, steps, store, "abc1234def") == 1
    [(name, version, labels, config)] = store.created
    assert (name, version) == ("demo-agent", 2)
    assert labels == ["production", "git-v2"]
    assert config["sha256"] == PROMPT.sha256 and config["git_commit"] == "abc1234def"
    assert config["git_version"] == 2
    # Volver a publicar no hace nada: la versión ya está y el texto coincide.
    assert [s.action for s in plan_publish(entries, store)] == ["up_to_date"]


@pytest.mark.parametrize(
    "published",
    [
        PublishedPrompt("demo-agent", 2, "Otro texto en el almacén.\n"),  # misma versión
        PublishedPrompt("demo-agent", 1, "Otro texto.\n", git_version=2),  # misma versión de Git
        PublishedPrompt("demo-agent", 5, "x"),  # el almacén va por delante de Git
        PublishedPrompt("demo-agent", 1, "x", git_version=3),  # y con la versión de Git guardada
    ],
)
def test_publish_never_rewrites_a_version_nor_goes_back(published: PublishedPrompt) -> None:
    [step] = plan_publish([Entry("demo", PROMPT)], FakeStore({"demo-agent": published}))
    assert step.action == "conflict"


def test_a_new_store_starts_at_the_current_git_version() -> None:
    # Regresión (12.P1): un almacén vacío numera desde 1 y Git va por la 2. Antes era un
    # conflicto, y las versiones antiguas de Git no se pueden subir (otro nombre de cliente).
    store = FakeStore()
    entries = [Entry("demo", PROMPT)]

    steps = plan_publish(entries, store)
    assert [s.action for s in steps] == ["create"]
    apply_publish(entries, steps, store, "abc1234def")

    assert store.published["demo-agent"] == PublishedPrompt("demo-agent", 1, PROMPT.text, 2)
    assert [s.action for s in plan_publish(entries, store)] == ["up_to_date"]
    # La siguiente versión de Git es la 2 del almacén.
    bumped = replace(PROMPT, version=3, text="v3\n")
    assert [s.action for s in plan_publish([Entry("demo", bumped)], store)] == ["create"]


def test_publish_can_skip_git_versions_that_were_never_published() -> None:
    store = FakeStore({"demo-agent": PublishedPrompt("demo-agent", 1, "v1\n", git_version=1)})
    [step] = plan_publish([Entry("demo", replace(PROMPT, version=4))], store)
    assert (step.action, step.detail) == ("create", "desde la v1")


def test_version_names_carry_the_git_version() -> None:
    assert version_name(3, "1a2b3c4d5e") == "git-v3-1a2b3c4"
    assert git_version_of("git-v3-1a2b3c4") == 3
    assert git_version_of("git-v12") == 12
    assert git_version_of("v3") is None and git_version_of(None) is None
