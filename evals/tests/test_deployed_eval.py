"""Eval contra el servicio desplegado (14 B.8a), sin red: el servicio local por ASGI."""

import json
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from genaipocs_core.adapters.memory import HashingEmbedding
from genaipocs_core.application.llm.pricing import ExchangeRate
from rag_evals.deployed_eval import (
    STRATEGIES,
    Target,
    estimate,
    main,
    run_deployed_eval,
    with_tokens,
    write_deployed_report,
)
from rag_evals.golden import CORPUS_PATH, load_golden
from rag_evals.retrieval_eval import local_settings, run_retrieval_eval
from retrieval.app import create_app
from retrieval.bootstrap import build_local_service, load_synthetic

TOKEN = "token-de-prueba"


async def local_transport() -> httpx.ASGITransport:
    settings = local_settings(CORPUS_PATH)
    embeddings = HashingEmbedding(1024)
    records, parents = await load_synthetic(settings, embeddings)
    service = build_local_service(settings, records=records, parents=parents, embeddings=embeddings)
    return httpx.ASGITransport(app=create_app(service, settings))


async def test_http_gives_the_same_metrics_as_the_service_in_process(tmp_path: Path) -> None:
    # Mismo servicio por HTTP y en proceso: si el contrato pierde un campo (filtros, metadatos
    # de la ACL, documento), las métricas dejan de coincidir.
    deployed = await run_deployed_eval(
        [Target("local", "http://test")], cloud="azure", transport=await local_transport()
    )
    report = deployed.report
    meta, items = load_golden()
    baseline = await run_retrieval_eval(items, meta, engines=["native"], strategies=STRATEGIES)

    assert [run.strategy for run in report.runs] == list(STRATEGIES)
    for over_http, in_process in zip(report.runs, baseline.runs, strict=True):
        assert over_http.engine.startswith("local (")
        assert over_http.overall.ndcg_at_k == in_process.overall.ndcg_at_k
        assert over_http.overall.hit_at_k == in_process.overall.hit_at_k
        assert over_http.acl_leaks == 0
    assert (report.documents, report.chunks) == (baseline.documents, baseline.chunks)
    assert report.embeddings == "azure:text-embedding-3-small-1024"

    # El informe lleva golden y fecha para comparar las tres nubes, y nunca la URL.
    json_path, md_path = write_deployed_report(deployed, tmp_path)
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert json_path.name == "retrieval-deployed.json"
    assert (data["golden"], data["measured_at"]) == ("v2", deployed.measured_at)
    assert set(data["targets"][0]) == {"label", "backend", "auth"}
    assert data["targets"][0]["auth"] == "sin token"
    assert data["failed"] == {}
    assert f"medido el {deployed.measured_at}, golden v2" in md_path.read_text(encoding="utf-8")


async def test_private_targets_send_the_token_and_never_write_it(tmp_path: Path) -> None:
    seen: set[str | None] = set()
    app = (await local_transport()).app

    async def guarded(scope, receive, send) -> None:  # type: ignore[no-untyped-def]
        headers = {k.decode(): v.decode() for k, v in scope.get("headers", [])}
        seen.add(headers.get("authorization"))
        await app(scope, receive, send)

    deployed = await run_deployed_eval(
        [Target("run", "https://svc.example", token_env="RUN_TOKEN")],
        cloud="gcp",
        strategies=["bm25"],
        environ={"RUN_TOKEN": TOKEN},
        transport=httpx.ASGITransport(app=guarded),
    )
    assert seen == {f"Bearer {TOKEN}"}
    json_path, md_path = write_deployed_report(deployed, tmp_path)
    for path in (json_path, md_path):
        content = path.read_text(encoding="utf-8")
        assert TOKEN not in content
        assert "svc.example" not in content  # el repo es público: ni la URL ni el host
    assert deployed.targets[0]["auth"] == "bearer"


async def test_a_missing_token_stops_before_any_call() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no debe llamar al servicio")

    with pytest.raises(ValueError, match="RUN_TOKEN"):
        await run_deployed_eval(
            [Target("run", "https://svc.example", token_env="RUN_TOKEN")],
            cloud="gcp",
            environ={},
            transport=httpx.MockTransport(handler),
        )


@pytest.mark.parametrize("value", ["sin-url", "pg=ftp://x", "=https://x", "pg=https://"])
def test_target_needs_label_and_url(value: str) -> None:
    with pytest.raises(ValueError, match="--target"):
        Target.parse(value)


def test_target_drops_query_and_refuses_credentials() -> None:
    assert Target.parse("pg=https://app.example/api/?sig=abc#x") == Target(
        "pg", "https://app.example/api"
    )
    with pytest.raises(ValueError, match="--token-env"):
        Target.parse("pg=https://user:pw@app.example")


def test_token_env_names_a_variable_of_an_existing_target() -> None:
    targets = [Target("pg", "https://a.example"), Target("rs", "https://b.example")]
    assert [t.token_env for t in with_tokens(targets, ["rs=RUN_TOKEN"])] == [None, "RUN_TOKEN"]
    with pytest.raises(ValueError, match="el nombre, no el token"):
        with_tokens(targets, ["rs=ey.token.largo"])
    with pytest.raises(ValueError, match="no existen"):
        with_tokens(targets, ["otro=RUN_TOKEN"])


def test_estimate_counts_queries_strategies_and_targets() -> None:
    _, items = load_golden()
    rate = ExchangeRate(Decimal("0.91"), "2026-12-08")
    one = estimate(items, targets=1, strategies=1, cloud="azure", rate=rate)
    all_ = estimate(items, targets=3, strategies=3, cloud="azure", rate=rate)
    assert all_.queries == len(items) * 9
    assert all_.tokens == one.tokens * 9
    assert Decimal(0) < all_.cost_eur < Decimal("0.01")  # el golden entero, menos de un céntimo


def test_dry_run_by_default_and_apply_needs_a_budget(capsys: pytest.CaptureFixture[str]) -> None:
    args = ["--cloud", "azure", "--target", "pg=https://app.example"]
    main(args)
    assert "Dry-run: nada enviado" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main([*args, "--apply"])
    assert "--budget-eur" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main([*args, "--apply", "--budget-eur", "0.00000001"])
    assert "supera el tope" in capsys.readouterr().err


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


async def test_a_failing_target_keeps_what_the_others_measured(tmp_path: Path) -> None:
    app = (await local_transport()).app

    async def one_down(scope, receive, send) -> None:  # type: ignore[no-untyped-def]
        headers = {k.decode(): v.decode() for k, v in scope.get("headers", [])}
        if headers["host"] == "down.example" and scope["path"] != "/health":
            await send({"type": "http.response.start", "status": 503, "headers": []})
            await send({"type": "http.response.body", "body": b""})
            return
        await app(scope, receive, send)

    deployed = await run_deployed_eval(
        [Target("caido", "https://down.example"), Target("sano", "https://up.example")],
        cloud="azure",
        strategies=["bm25"],
        transport=httpx.ASGITransport(app=one_down),
    )
    assert [target["label"] for target in deployed.targets] == ["sano"]
    assert len(deployed.report.runs) == 1
    assert deployed.failed == {"caido": "HTTP 503"}
    json_path, md_path = write_deployed_report(deployed, tmp_path)
    assert "| caido | ❌ sin medir: HTTP 503 |" in md_path.read_text(encoding="utf-8")
    for path in (json_path, md_path):
        assert "down.example" not in path.read_text(encoding="utf-8")
