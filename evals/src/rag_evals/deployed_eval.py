"""Evals de retrieval contra el servicio desplegado (14 B.8a): el golden v2 por HTTP.

Las mismas métricas que `retrieval_eval`, pero preguntando al servicio `retrieval` ya desplegado
(`POST /search/<estrategia>`) en lugar de construir el backend en este proceso: mide lo que de
verdad corre en la nube (imagen, identidad gestionada, red privada) y no lo que hay en el portátil.

    uv run python -m rag_evals.deployed_eval --cloud azure \
        --target azure-pgvector=https://<app>.azurecontainerapps.io \
        --target azure-search=https://<app>.azurecontainerapps.io
    → evals/reports/<nube>/retrieval-deployed.{md,json}

Coste: el embedding de cada consulta lo paga el servicio (céntimos con el golden entero); las
estrategias sin LLM no llaman al modelo. La latencia se mide desde este equipo e incluye la red.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast, get_args

import httpx

from genaipocs_core.adapters.memory import HashingEmbedding
from genaipocs_core.application.retrieval import QueryFilters, RetrievalRequest, RetrievalResponse
from genaipocs_core.ports.vector_store import SearchResult, VectorRecord
from rag_evals.golden import CORPUS_PATH, DATASET_PATH, load_golden
from rag_evals.golden import verify_corpus as verify_corpus_hash
from rag_evals.retrieval_eval import (
    CLOUD_EMBEDDINGS,
    Cloud,
    RetrievalReport,
    RunSummary,
    cloud_reports_dir,
    evaluate_service,
    local_settings,
    summarize,
    write_report,
)
from retrieval.bootstrap import load_synthetic

type DeployedStrategy = Literal["bm25", "vector", "hybrid"]
# Sin LLM: el servicio no llama al modelo de chat y el coste es solo el embedding de la consulta.
STRATEGIES: tuple[DeployedStrategy, ...] = get_args(DeployedStrategy.__value__)
REPORT_NAME = "retrieval-deployed"
FILTER_KEYS = frozenset(QueryFilters.model_fields)


@dataclass(frozen=True, slots=True)
class Target:
    """Un servicio desplegado: la etiqueta del informe y su URL base."""

    label: str
    url: str

    @classmethod
    def parse(cls, value: str) -> Target:
        label, sep, url = value.partition("=")
        if not sep or not label or not url.startswith(("https://", "http://")):
            raise ValueError(f"--target espera etiqueta=https://..., no {value!r}")
        return cls(label, url.rstrip("/"))


class HttpRetrievalService:
    """`retrieve` sobre `POST /search/<estrategia>`: lo que `evaluate_service` necesita."""

    def __init__(self, http: httpx.AsyncClient, url: str) -> None:
        self._http = http
        self._url = url

    async def retrieve(self, request: RetrievalRequest) -> RetrievalResponse:
        unknown = set(request.filters) - FILTER_KEYS
        if unknown:
            raise ValueError(f"Filtros que el servicio no admite: {sorted(unknown)}")
        response = await self._http.post(
            f"{self._url}/search/{request.strategy}",
            json={
                "query": request.query,
                "filters": dict(request.filters),
                "top_k": request.top_k,
                "candidate_k": request.candidate_k,
            },
        )
        response.raise_for_status()
        body = response.json()
        return RetrievalResponse(
            results=[
                SearchResult(
                    VectorRecord(hit["id"], hit["text"], [], hit["metadata"]), hit["score"]
                )
                for hit in body["hits"]
            ],
            queries=tuple(body["queries"]),
            filters=body["filters"],
        )


async def describe(http: httpx.AsyncClient, target: Target) -> str:
    """El backend que dice el `/health` del servicio (despierta además la réplica)."""
    response = await http.get(f"{target.url}/health")
    response.raise_for_status()
    return str(response.json().get("embeddings", "?"))


async def run_deployed_eval(
    targets: Sequence[Target],
    *,
    cloud: Cloud,
    dataset: Path = DATASET_PATH,
    corpus: Path = CORPUS_PATH,
    strategies: Sequence[DeployedStrategy] = STRATEGIES,
    top_k: int = 5,
    candidate_k: int = 20,
    transport: httpx.AsyncBaseTransport | None = None,
) -> RetrievalReport:
    if not targets:
        raise ValueError("Se necesita al menos un --target")
    meta, items = load_golden(dataset)
    verify_corpus_hash(meta, corpus)
    # Solo para contar documentos y chunks del corpus que indexó el servicio (local, sin coste).
    records, parents = await load_synthetic(local_settings(corpus), HashingEmbedding(1024))
    runs: list[RunSummary] = []
    # El arranque en frío de Container Apps (escala a cero) tarda hasta ~1 min.
    async with httpx.AsyncClient(timeout=90.0, transport=transport) as http:
        for target in targets:
            backend = await describe(http, target)
            service = HttpRetrievalService(http, target.url)
            for strategy in strategies:
                outcomes = await evaluate_service(
                    service, items, strategy=strategy, top_k=top_k, candidate_k=candidate_k
                )
                runs.append(summarize(f"{target.label} ({backend})", strategy, outcomes, top_k))
    return RetrievalReport(
        meta, top_k, candidate_k, CLOUD_EMBEDDINGS[cloud], len(parents), len(records), runs
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cloud", choices=list(CLOUD_EMBEDDINGS), required=True)
    parser.add_argument("--target", action="append", required=True, help="etiqueta=URL base")
    parser.add_argument("--strategy", action="append", choices=list(STRATEGIES))
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--candidate-k", type=int, default=20)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    try:
        targets = [Target.parse(value) for value in args.target]
    except ValueError as error:
        parser.error(str(error))
    cloud = cast(Cloud, args.cloud)
    report = asyncio.run(
        run_deployed_eval(
            targets,
            cloud=cloud,
            strategies=args.strategy or STRATEGIES,
            top_k=args.top_k,
            candidate_k=args.candidate_k,
        )
    )
    json_path, md_path = write_report(report, args.out or cloud_reports_dir(cloud), REPORT_NAME)
    print(f"Informe: {md_path} y {json_path}")
    for run in report.runs:
        s = run.overall
        print(
            f"{run.engine} {run.strategy:>7}  hit@{report.top_k}={s.hit_at_k:.3f} "
            f"ndcg={s.ndcg_at_k:.3f} fugas={run.acl_leaks} p50={run.latency_p50_ms:.0f} ms"
        )


if __name__ == "__main__":
    main()
