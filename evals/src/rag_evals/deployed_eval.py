"""Evals de retrieval contra el servicio desplegado (14 B.8a): el golden v2 por HTTP.

Las mismas métricas que `retrieval_eval`, pero preguntando al servicio `retrieval` ya desplegado
(`POST /search/<estrategia>`) en lugar de construir el backend en este proceso: mide lo que de
verdad corre en la nube (imagen, identidad gestionada, red privada) y no lo que hay en el portátil.
Sirve para las tres nubes (13, 14 B y 15).

    uv run python -m rag_evals.deployed_eval --cloud azure \
        --target azure-pgvector=https://<app>.azurecontainerapps.io \
        --target azure-search=https://<app>.azurecontainerapps.io            # dry-run: estimación
    uv run python -m rag_evals.deployed_eval ... --apply --budget-eur 0.10   # lo ejecuta
    → evals/reports/<nube>/retrieval-deployed.{md,json}

Servicio privado (IAM de Cloud Run, IAM de AWS): `--token-env etiqueta=VARIABLE` manda
`Authorization: Bearer` con el token de esa variable de entorno; nunca por argumento (quedaría en
el historial) y nunca en el informe.

Coste: cada consulta hace que el servicio pague un embedding (el LLM no se usa). Por eso es
dry-run por defecto: estima consultas, tokens y euros, y `--apply` exige un `--budget-eur` que
cubra la estimación. La latencia se mide desde este equipo e incluye la red.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal, cast, get_args
from urllib.parse import urlsplit, urlunsplit

import httpx

from genaipocs_core.adapters.memory import HashingEmbedding
from genaipocs_core.application.llm.pricing import ExchangeRate, format_eur
from genaipocs_core.application.retrieval import QueryFilters, RetrievalRequest, RetrievalResponse
from genaipocs_core.ports.vector_store import SearchResult, VectorRecord
from rag_evals.golden import CORPUS_PATH, DATASET_PATH, GoldenItem, load_golden
from rag_evals.golden import verify_corpus as verify_corpus_hash
from rag_evals.retrieval_eval import (
    CLOUD_EMBEDDINGS,
    Cloud,
    RetrievalReport,
    RunSummary,
    cloud_reports_dir,
    evaluate_service,
    local_settings,
    render_markdown,
    summarize,
)
from retrieval.bootstrap import load_synthetic

type DeployedStrategy = Literal["bm25", "vector", "hybrid"]
# Sin LLM: el servicio no llama al modelo de chat y el coste es solo el embedding de la consulta.
STRATEGIES: tuple[DeployedStrategy, ...] = get_args(DeployedStrategy.__value__)
REPORT_NAME = "retrieval-deployed"
FILTER_KEYS = frozenset(QueryFilters.model_fields)
# USD por millón de tokens del modelo de embeddings de cada nube (CLOUD_EMBEDDINGS). Orientativos
# (26-12-2026): revisarlos en la página oficial antes de sacar conclusiones.
EMBEDDING_USD_PER_MILLION: Mapping[Cloud, Decimal] = {
    "azure": Decimal("0.02"),
    "aws": Decimal("0.02"),
    "gcp": Decimal("0.15"),
}
# Cota superior de tokens (en español salen ~4 caracteres por token).
CHARS_PER_TOKEN = 3


@dataclass(frozen=True, slots=True)
class Target:
    """Un servicio desplegado: etiqueta del informe, URL base (sin query) y token opcional."""

    label: str
    url: str
    token_env: str | None = None

    @classmethod
    def parse(cls, value: str) -> Target:
        label, sep, raw = value.partition("=")
        parts = urlsplit(raw)
        if not sep or not label or parts.scheme not in ("https", "http") or not parts.hostname:
            raise ValueError(f"--target espera etiqueta=https://..., no {value!r}")
        if parts.username or parts.password:
            raise ValueError("--target sin credenciales en la URL: usa --token-env")
        # Sin query ni fragmento: solo la URL base a la que se añaden las rutas.
        return cls(label, urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", "")))

    def headers(self, environ: Mapping[str, str]) -> dict[str, str]:
        if self.token_env is None:
            return {}
        token = environ.get(self.token_env, "")
        if not token:
            raise ValueError(f"{self.label}: la variable {self.token_env} no tiene token")
        return {"Authorization": f"Bearer {token}"}


def with_tokens(targets: Sequence[Target], token_envs: Sequence[str]) -> list[Target]:
    """`--token-env etiqueta=VARIABLE`: el nombre de la variable, nunca el token."""
    by_label: dict[str, str] = {}
    for value in token_envs:
        label, sep, name = value.partition("=")
        if not sep or not name.isidentifier():
            raise ValueError("--token-env espera etiqueta=VARIABLE (el nombre, no el token)")
        by_label[label] = name
    unknown = set(by_label) - {target.label for target in targets}
    if unknown:
        raise ValueError(f"--token-env de objetivos que no existen: {sorted(unknown)}")
    return [
        Target(target.label, target.url, by_label.get(target.label, target.token_env))
        for target in targets
    ]


@dataclass(frozen=True, slots=True)
class Estimate:
    queries: int
    tokens: int
    cost_eur: Decimal


def estimate(
    items: Sequence[GoldenItem],
    *,
    targets: int,
    strategies: int,
    cloud: Cloud,
    rate: ExchangeRate,
) -> Estimate:
    """Cota superior: un embedding por consulta, estrategia y objetivo."""
    per_pass = sum(math.ceil(len(item.question) / CHARS_PER_TOKEN) for item in items)
    passes = targets * strategies
    tokens = per_pass * passes
    usd = EMBEDDING_USD_PER_MILLION[cloud] * tokens / Decimal(1_000_000)
    return Estimate(len(items) * passes, tokens, rate.to_eur(usd))


class HttpRetrievalService:
    """`retrieve` sobre `POST /search/<estrategia>`: lo que `evaluate_service` necesita."""

    def __init__(self, http: httpx.AsyncClient, url: str, headers: Mapping[str, str]) -> None:
        self._http = http
        self._url = url
        self._headers = dict(headers)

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
            headers=self._headers,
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


@dataclass(frozen=True, slots=True)
class DeployedReport:
    report: RetrievalReport
    measured_at: str
    # Sin la URL: el informe es público y el host puede llevar datos de la cuenta (el número de
    # proyecto en Cloud Run).
    targets: list[dict[str, str]] = field(default_factory=list)
    # Objetivos que fallaron: etiqueta → motivo, también sin URL.
    failed: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            **self.report.to_dict(),
            "golden": f"v{self.report.dataset.version}",
            "measured_at": self.measured_at,
            "targets": self.targets,
            "failed": self.failed,
        }


def failure_reason(error: Exception) -> str:
    """Motivo sin el mensaje: el de httpx lleva la URL."""
    if isinstance(error, httpx.HTTPStatusError):
        return f"HTTP {error.response.status_code}"
    return type(error).__name__


async def run_deployed_eval(
    targets: Sequence[Target],
    *,
    cloud: Cloud,
    dataset: Path = DATASET_PATH,
    corpus: Path = CORPUS_PATH,
    strategies: Sequence[DeployedStrategy] = STRATEGIES,
    top_k: int = 5,
    candidate_k: int = 20,
    environ: Mapping[str, str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> DeployedReport:
    if not targets:
        raise ValueError("Se necesita al menos un --target")
    # Antes de la primera llamada: un token que falta para la ejecución sin gastar nada.
    env = os.environ if environ is None else environ
    headers = {target.label: target.headers(env) for target in targets}
    meta, items = load_golden(dataset)
    verify_corpus_hash(meta, corpus)
    # Solo para contar documentos y chunks del corpus que indexó el servicio (local, sin coste).
    records, parents = await load_synthetic(local_settings(corpus), HashingEmbedding(1024))
    measured_at = datetime.now(UTC).date().isoformat()

    async def measure(
        http: httpx.AsyncClient, target: Target
    ) -> tuple[dict[str, str], list[RunSummary]]:
        health = await http.get(f"{target.url}/health", headers=headers[target.label])
        health.raise_for_status()
        backend = str(health.json().get("embeddings", "?"))
        service = HttpRetrievalService(http, target.url, headers[target.label])
        runs: list[RunSummary] = []
        for strategy in strategies:
            outcomes = await evaluate_service(
                service, items, strategy=strategy, top_k=top_k, candidate_k=candidate_k
            )
            runs.append(summarize(f"{target.label} ({backend})", strategy, outcomes, top_k))
        described = {
            "label": target.label,
            "backend": backend,
            "auth": "bearer" if target.token_env else "sin token",
        }
        return described, runs

    # Servicios distintos, a la vez; dentro de cada uno, una petición cada vez: la latencia no
    # incluye cola propia, pero sí compartir este equipo y su red con los demás. El arranque en
    # frío (escala a cero) tarda hasta ~1 min.
    async with httpx.AsyncClient(timeout=90.0, transport=transport) as http:
        results = await asyncio.gather(
            *(measure(http, target) for target in targets), return_exceptions=True
        )
    # Si falla un objetivo, se conserva lo ya medido (y pagado) de los demás.
    measured: list[tuple[dict[str, str], list[RunSummary]]] = []
    errors: dict[str, Exception] = {}
    for target, result in zip(targets, results, strict=True):
        if isinstance(result, Exception):
            errors[target.label] = result
        elif isinstance(result, BaseException):
            raise result
        else:
            measured.append(result)
    if not measured:
        raise next(iter(errors.values()))
    failed = {label: failure_reason(error) for label, error in errors.items()}
    described = [description for description, _ in measured]
    runs = [run for _, target_runs in measured for run in target_runs]
    report = RetrievalReport(
        meta, top_k, candidate_k, CLOUD_EMBEDDINGS[cloud], len(parents), len(records), runs
    )
    return DeployedReport(report, measured_at, described, failed)


def render_deployed_markdown(deployed: DeployedReport) -> str:
    lines = [
        render_markdown(deployed.report).rstrip("\n"),
        "",
        f"## Servicios desplegados (medido el {deployed.measured_at}, "
        f"golden v{deployed.report.dataset.version})",
        "",
        "| Etiqueta | Backend | Autenticación |",
        "|---|---|---|",
        *(f"| {t['label']} | `{t['backend']}` | {t['auth']} |" for t in deployed.targets),
        *(f"| {label} | ❌ sin medir: {why} | — |" for label, why in deployed.failed.items()),
    ]
    return "\n".join(lines) + "\n"


def write_deployed_report(deployed: DeployedReport, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path, md_path = out_dir / f"{REPORT_NAME}.json", out_dir / f"{REPORT_NAME}.md"
    json_path.write_text(
        json.dumps(deployed.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    md_path.write_text(render_deployed_markdown(deployed), encoding="utf-8", newline="\n")
    return json_path, md_path


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cloud", choices=list(CLOUD_EMBEDDINGS), required=True)
    parser.add_argument("--target", action="append", required=True, help="etiqueta=URL base")
    parser.add_argument(
        "--token-env", action="append", default=[], help="etiqueta=VARIABLE con el bearer token"
    )
    parser.add_argument("--strategy", action="append", choices=list(STRATEGIES))
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--candidate-k", type=int, default=20)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--apply", action="store_true", help="Ejecuta (sin él, solo estima).")
    parser.add_argument("--budget-eur", type=Decimal, help="Tope en euros; exigido con --apply.")
    args = parser.parse_args(argv)
    try:
        targets = with_tokens([Target.parse(value) for value in args.target], args.token_env)
    except ValueError as error:
        parser.error(str(error))
    if args.apply and args.budget_eur is None:
        parser.error("--apply exige --budget-eur (tope en euros)")
    cloud = cast(Cloud, args.cloud)
    strategies: Sequence[DeployedStrategy] = args.strategy or STRATEGIES

    from genaipocs_core.config import Settings

    rate = Settings().costs.exchange_rate()
    _, items = load_golden()
    cost = estimate(items, targets=len(targets), strategies=len(strategies), cloud=cloud, rate=rate)
    print(
        f"Estimación: {cost.queries} consultas, ≤ {cost.tokens} tokens de embedding, "
        f"≤ {format_eur(cost.cost_eur)} ({rate.describe()})."
    )
    if not args.apply:
        print("Dry-run: nada enviado. Con --apply --budget-eur N se ejecuta.")
        return
    if cost.cost_eur > args.budget_eur:
        parser.error(f"La estimación supera el tope de {args.budget_eur} €")
    deployed = asyncio.run(
        run_deployed_eval(
            targets,
            cloud=cloud,
            strategies=strategies,
            top_k=args.top_k,
            candidate_k=args.candidate_k,
        )
    )
    json_path, md_path = write_deployed_report(deployed, args.out or cloud_reports_dir(cloud))
    print(f"Informe: {md_path} y {json_path}")
    for run in deployed.report.runs:
        s = run.overall
        print(
            f"{run.engine} {run.strategy:>7}  hit@{deployed.report.top_k}={s.hit_at_k:.3f} "
            f"ndcg={s.ndcg_at_k:.3f} fugas={run.acl_leaks} p50={run.latency_p50_ms:.0f} ms"
        )
    if deployed.failed:
        raise SystemExit(f"Informe parcial. Objetivos sin medir: {deployed.failed}")


if __name__ == "__main__":
    main()
