"""Eval contra el servicio desplegado (14 B.8a), sin red: el servicio local por ASGI."""

from pathlib import Path

import httpx
import pytest

from genaipocs_core.adapters.memory import HashingEmbedding
from rag_evals.deployed_eval import REPORT_NAME, STRATEGIES, Target, run_deployed_eval
from rag_evals.golden import CORPUS_PATH, load_golden
from rag_evals.retrieval_eval import local_settings, run_retrieval_eval, write_report
from retrieval.app import create_app
from retrieval.bootstrap import build_local_service, load_synthetic


async def local_transport() -> httpx.ASGITransport:
    settings = local_settings(CORPUS_PATH)
    embeddings = HashingEmbedding(1024)
    records, parents = await load_synthetic(settings, embeddings)
    service = build_local_service(settings, records=records, parents=parents, embeddings=embeddings)
    return httpx.ASGITransport(app=create_app(service, settings))


async def test_http_gives_the_same_metrics_as_the_service_in_process(tmp_path: Path) -> None:
    # Mismo servicio por HTTP y en proceso: si el contrato pierde un campo (filtros, metadatos
    # de la ACL, documento), las métricas dejan de coincidir.
    report = await run_deployed_eval(
        [Target("local", "http://test")], cloud="azure", transport=await local_transport()
    )
    meta, items = load_golden()
    baseline = await run_retrieval_eval(items, meta, engines=["native"], strategies=STRATEGIES)

    assert [run.strategy for run in report.runs] == list(STRATEGIES)
    for deployed, in_process in zip(report.runs, baseline.runs, strict=True):
        assert deployed.engine.startswith("local (")
        assert deployed.overall.ndcg_at_k == in_process.overall.ndcg_at_k
        assert deployed.overall.hit_at_k == in_process.overall.hit_at_k
        assert deployed.acl_leaks == 0
    assert (report.documents, report.chunks) == (baseline.documents, baseline.chunks)
    assert report.embeddings == "azure:text-embedding-3-small-1024"

    json_path, md_path = write_report(report, tmp_path, REPORT_NAME)
    assert json_path.name == "retrieval-deployed.json"
    assert "| local (" in md_path.read_text(encoding="utf-8")


@pytest.mark.parametrize("value", ["sin-url", "pg=ftp://x", "=https://x"])
def test_target_needs_label_and_url(value: str) -> None:
    with pytest.raises(ValueError, match="--target"):
        Target.parse(value)


def test_target_strips_the_trailing_slash() -> None:
    assert Target.parse("pg=https://app.example/") == Target("pg", "https://app.example")


async def test_a_failing_service_stops_the_eval() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"embeddings": "pgvector:azure:diskann"})
        return httpx.Response(503, json={"detail": "sin backend"})

    with pytest.raises(httpx.HTTPStatusError):
        await run_deployed_eval(
            [Target("pg", "https://app.example")],
            cloud="azure",
            transport=httpx.MockTransport(handler),
        )
