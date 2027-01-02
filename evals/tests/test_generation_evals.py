from decimal import Decimal

import pytest

from genaipocs_core.adapters import llm_factory
from genaipocs_core.adapters.llm_factory import build_gateway, build_judge_llm
from genaipocs_core.adapters.local_retrieval import LocalRetrieval
from genaipocs_core.adapters.memory import FakeLLM, HashingEmbedding, RecordingTracer
from genaipocs_core.application.llm.gateway import ObservedLLM
from genaipocs_core.application.llm.pricing import PriceTable
from genaipocs_core.application.retrieval import RetrievalService
from genaipocs_core.config import GcpSettings, GeminiSettings, LLMProvider, Settings
from genaipocs_core.domain.retrieval import AccessScope
from genaipocs_core.ports.llm import ChatMessage, Role
from genaipocs_core.ports.vector_store import VectorRecord
from rag_evals.generation_eval import (
    GenerationOutcome,
    _out_dir,
    evaluate_generation,
    render_markdown,
    run_generation_eval,
    stratified_sample,
    summarize_generation,
)
from rag_evals.golden import CORPUS_PATH, DATASET_PATH, GoldenItem, load_golden
from rag_evals.judges import JudgeError, JudgeSample, JudgeScores
from rag_evals.metering import BudgetExceededError, CostMeter
from rag_evals.retrieval_eval import REPORTS_DIR

POLICY = "Refundable: yes, up to 48 hours before the session."
SECRET = "Internal: gift cards are valid for twelve months."


def _item(item_id: str = "q", **extra: object) -> GoldenItem:
    data: dict[str, object] = {
        "id": item_id,
        "question": "refund hours before the session",
        "language": "en",
        "question_type": "factual",
        "topic": "t",
        "doc_type": "policy",
        "relevance": {"policy": 2},
        "expected_answer": "Up to 48 hours before.",
        "evidence": ["48 hours"],
    }
    return GoldenItem.model_validate({**data, **extra})


async def _service(llm: FakeLLM | None = None) -> RetrievalService:
    embeddings = HashingEmbedding(32)
    records = [
        VectorRecord(
            "policy::0000",
            POLICY,
            await embeddings.embed_query(POLICY),
            {"document_id": "policy", "acl": "public", "title": "Policy"},
        ),
        VectorRecord(
            "handbook::0000",
            SECRET,
            await embeddings.embed_query(SECRET),
            {"document_id": "handbook", "acl": "internal", "title": "Handbook"},
        ),
    ]
    return RetrievalService(LocalRetrieval(records, embeddings=embeddings), llm=llm)


async def test_extractive_answer_is_scored_and_cited_from_the_source() -> None:
    service = await _service()
    [outcome] = await evaluate_generation(
        service, [_item()], strategy="bm25", top_k=3, candidate_k=10
    )
    assert not outcome.abstained and not outcome.rejected
    assert outcome.has_evidence
    assert (outcome.citations, outcome.valid_citations, outcome.relevant_citations) == (1, 1, 1)
    assert outcome.leaks == ()


async def test_audit_flags_internal_citations_even_with_a_leaky_scope() -> None:
    service = await _service()
    item = GoldenItem(
        id="acl",
        question="gift cards twelve months",
        language="en",
        question_type="acl_adversarial",
        topic="t",
        forbidden_document_ids=["handbook"],
    )
    leaky = AccessScope(allowed_acls=("public", "internal"))
    [outcome] = await evaluate_generation(
        service, [item], strategy="bm25", top_k=3, candidate_k=10, scope=leaky
    )
    assert outcome.leaks == ("handbook",)


async def test_llm_mode_counts_invented_quotes_as_rejected() -> None:
    valid = '{"evidence": [{"source_id": "policy::0000", "quote": "up to 48 hours"}]}'
    invented = '{"evidence": [{"source_id": "policy::0000", "quote": "up to 72 hours"}]}'
    service = await _service(FakeLLM([valid, invented]))
    good, bad = await evaluate_generation(
        service, [_item("a"), _item("b")], strategy="bm25", top_k=3, candidate_k=10, mode="llm"
    )
    assert good.has_evidence and good.valid_citations == 1
    assert bad.rejected and not bad.has_evidence


class _BrokenJudge:
    name = "broken"

    async def score(self, sample: JudgeSample) -> JudgeScores:
        raise JudgeError("El juez debe etiquetar cada contexto exactamente una vez")


async def test_incoherent_judge_verdict_is_counted_not_scored_nor_fatal() -> None:
    service = await _service()
    [outcome] = await evaluate_generation(
        service, [_item()], strategy="bm25", top_k=3, candidate_k=10, judge=_BrokenJudge()
    )
    assert outcome.judge is None and outcome.judge_error is not None
    assert outcome.answer
    summary = summarize_generation("native", "bm25", "extractive", "broken", [outcome])
    assert (summary.judged, summary.judge_errors) == (0, 1)
    [sample] = summary.samples
    assert sample.id == "q" and sample.scores is None


async def test_judge_llm_is_separate_from_the_generator() -> None:
    meta, items = load_golden(DATASET_PATH)
    sample = stratified_sample(items, 3)
    verdict = '{"answer_claims": [], "relevance": 3, "contexts": [], "reference_claims": []}'
    generator, judge = FakeLLM(["{}"] * 3), FakeLLM([verdict] * 3)
    report = await run_generation_eval(
        sample,
        meta,
        corpus=CORPUS_PATH,
        engines=("native",),
        judge="native",
        llm=generator,
        judge_llm=judge,
    )
    assert generator.calls == [] and judge.calls
    assert report.runs[0].judge_errors == len(judge.calls)


def test_summary_separates_abstention_types_and_judge_means() -> None:
    answered = _item("ok")
    abstained = _item("abst")
    unanswerable = GoldenItem(
        id="none", question="q", language="en", question_type="unanswerable", topic="t"
    )
    outcomes = [
        GenerationOutcome(
            answered, False, False, 2, 2, 1, True, (), 10.0, JudgeScores(1.0, 0.5, None, None)
        ),
        GenerationOutcome(abstained, True, False, 0, 0, 0, False, (), 20.0),
        GenerationOutcome(unanswerable, False, False, 1, 1, 0, False, ("handbook",), 30.0),
    ]
    summary = summarize_generation("native", "bm25", "extractive", "native", outcomes)
    assert summary.answer_evidence == 0.5
    assert summary.false_abstention == 0.5
    assert summary.correct_abstention == 0.0
    assert summary.citation_validity == 1.0
    assert summary.citation_precision == 0.5
    assert summary.citations_per_answer == 2.0
    assert summary.acl_leaks == 1
    assert summary.judged == 1
    assert summary.judge_scores["faithfulness"] == 1.0
    assert summary.judge_scores["context_recall"] is None
    assert summary.missed == ["abst"]


def test_stratified_sample_alternates_question_types() -> None:
    items = [
        _item("f1"),
        _item("f2"),
        _item("f3"),
        GoldenItem(id="u1", question="q", language="en", question_type="unanswerable", topic="t"),
    ]
    assert [item.id for item in stratified_sample(items, 3)] == ["f1", "u1", "f2"]
    with pytest.raises(ValueError):
        stratified_sample(items, 0)


async def test_local_generation_eval_on_golden_subset_has_no_leaks() -> None:
    meta, items = load_golden(DATASET_PATH)
    sample = stratified_sample(items, 15)
    report = await run_generation_eval(sample, meta, corpus=CORPUS_PATH, engines=("native",))
    [run] = report.runs
    assert run.acl_leaks == 0
    assert run.citation_validity == 1.0
    assert run.rejected == 0
    assert "Evals de generacion" in render_markdown(report)
    with pytest.raises(ValueError, match="LLM"):
        await run_generation_eval(sample, meta, corpus=CORPUS_PATH, mode="llm")


async def test_cost_meter_accumulates_and_stops_at_budget() -> None:
    forwarded = RecordingTracer()
    meter = CostMeter(budget_eur=Decimal("0.0000001"), forward_to=forwarded)
    llm = ObservedLLM(
        FakeLLM(["uno dos tres"], model="gpt-4.1-nano"),
        tracer=meter,
        prices=PriceTable(),
        name="eval",
    )
    await llm.complete([ChatMessage(Role.USER, "hola " * 50)])
    snapshot = meter.snapshot()
    assert snapshot.calls == 1 and snapshot.unpriced_calls == 0
    assert Decimal(snapshot.cost_eur) > 0
    # Se acumula en dólares (precios del proveedor) y se muestra en euros con el tipo fijado.
    assert Decimal(snapshot.cost_eur) == (Decimal(snapshot.cost_usd) * Decimal("0.91")).quantize(
        Decimal("0.000001")
    )
    assert snapshot.eur_per_usd == "0.91" and snapshot.budget_eur == "1E-7"
    assert forwarded.records[0].cost_usd == Decimal(snapshot.cost_usd)
    assert snapshot.calls_by_model == {"gpt-4.1-nano": 1}
    assert snapshot.cost_by_model == {"gpt-4.1-nano": snapshot.cost_eur}
    with pytest.raises(BudgetExceededError):
        await llm.complete([ChatMessage(Role.USER, "otra")])


@pytest.mark.parametrize("role", ["gateway", "judge"])
async def test_the_budget_counts_gemini_at_its_location_price(
    role: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con Gemini en `eu`, el mismo caso gasta más que en `global`, y el tope salta antes."""
    model = "gemini-4-hydrogen" if role == "gateway" else "gemini-4-argon"

    def fake(*_: object, **__: object) -> FakeLLM:
        return FakeLLM(["uno dos tres"] * 2, model=model)

    monkeypatch.setattr(llm_factory, "build_provider_llm", fake)
    monkeypatch.setattr(llm_factory, "build_judge_provider_llm", fake)

    async def spend(location: str, budget_eur: Decimal = Decimal(1)) -> Decimal:
        settings = Settings(
            _env_file=None,
            llm_provider=LLMProvider.GCP,
            gcp=GcpSettings(project="genaipocs-dev"),
            gemini=GeminiSettings(location=location),
        )
        meter = CostMeter(budget_eur=budget_eur)
        build = build_gateway if role == "gateway" else build_judge_llm
        llm = build(settings, tracer=meter)
        for _ in range(2):
            await llm.complete([ChatMessage(Role.USER, "hola " * 50)])
        return meter.cost_eur

    world, eu = await spend("global"), await spend("eu")

    assert 0 < world < eu
    # Un tope entre el coste de una llamada en `global` y en `eu`: la primera en `eu` lo agota.
    budget = (world / 2 + eu / 2) / 2
    await spend("global", budget)
    with pytest.raises(BudgetExceededError):
        await spend("eu", budget)


async def test_cost_meter_refuses_to_continue_with_unpriced_models() -> None:
    meter = CostMeter(budget_eur=Decimal(1))
    llm = ObservedLLM(FakeLLM(["x"]), tracer=meter, prices=PriceTable(), name="eval")
    await llm.complete([ChatMessage(Role.USER, "hola")])
    assert meter.snapshot().unpriced_calls == 1
    with pytest.raises(BudgetExceededError, match="sin precio"):
        await llm.complete([ChatMessage(Role.USER, "hola")])
    with pytest.raises(ValueError):
        CostMeter(budget_eur=Decimal(0))


def test_without_llm_the_report_feeds_the_gate() -> None:
    """Sin LLM (coste 0), el informe que lee el gate; con LLM, la carpeta de la nube."""
    assert _out_dir(needs_llm=False) == REPORTS_DIR
