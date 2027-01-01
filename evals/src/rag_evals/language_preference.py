"""Idioma del cliente en `search_knowledge` (fase 15.4): filtro (antes) o preferencia (ahora).

    uv run python -m rag_evals.language_preference [--engine pgvector] [--check]       # coste 0
    uv run python -m rag_evals.language_preference --embeddings gcp --budget-eur 0.05  # coste

Las guías de recinto y las fichas de evento solo están en inglés, y el agente busca en el idioma
del cliente: con un filtro, un cliente en español no llega a ellas. Se mide Hit@3 con las preguntas
en español del golden, tal como las hace la tool, en tres grupos:

- `solo en inglés`: recintos y eventos. Es lo que se arregla.
- `políticas y FAQ`: existen en los dos idiomas. No deben empeorar, y solo cuenta la versión en
  español (relevancia 2), no su traducción.
- `políticas y FAQ con filtros`: lo mismo con la ciudad o el tipo que añade el agente.

Con `hashing`, la búsqueda vectorial no entiende idiomas: solo acierta por nombres propios. Para
sacar conclusiones del modo `vector` hacen falta embeddings reales.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path
from typing import Literal, get_args

from genaipocs_core.adapters.local_retrieval import LocalRetrieval
from genaipocs_core.application.llm.pricing import DEFAULT_EXCHANGE_RATE, ExchangeRate
from genaipocs_core.application.retrieval import RetrievalRequest, RetrievalService
from genaipocs_core.application.tools import ToolContext
from genaipocs_core.application.tools.knowledge import (
    CUSTOMER_SCOPE,
    SearchKnowledgeArgs,
    build_knowledge_tools,
)
from genaipocs_core.ports.retrieval import RetrievalPort
from genaipocs_core.ports.vector_store import EmbeddingPort, VectorRecord
from rag_evals.databases import database_backend
from rag_evals.golden import CORPUS_PATH, GoldenItem, load_golden
from rag_evals.retrieval_eval import REPORTS_DIR, document_of, local_settings
from rag_evals.semantic_cache import (
    EMBEDDING_PRICE_PER_MILLION,
    Backend,
    CloudBackend,
    FrozenEmbedding,
    build_embeddings,
    embed_as_queries,
    report_dir,
)
from retrieval.bootstrap import load_synthetic

type Engine = Literal["native", "pgvector"]
type Strategy = Literal["vector", "bm25", "hybrid"]
STRATEGIES: tuple[Strategy, ...] = ("vector", "bm25", "hybrid")
# Las que usan los agentes (`RetrievalSettings.agent_strategy`): solo estas bloquean.
AGENT_STRATEGIES = ("vector", "hybrid")
GROUPS = ("solo en inglés", "políticas y FAQ", "políticas y FAQ con filtros")
TOP_K = 3


@dataclass(frozen=True, slots=True)
class Row:
    engine: str
    strategy: str
    group: str
    questions: int
    hits_filter: int
    hits_preference: int
    lost: list[str]  # acertaba con el filtro y ya no


@dataclass(frozen=True, slots=True)
class LanguageReport:
    embeddings: str
    top_k: int
    rows: list[Row]
    cost_eur: str | None = None


def group_of(item: GoldenItem) -> str:
    if item.question_type == "cross_lingual":
        return GROUPS[0]
    return GROUPS[2] if item.filters else GROUPS[1]


def spanish_items() -> list[GoldenItem]:
    _, items = load_golden()
    return [i for i in items if i.language == "es" and i.answerable]


def tool_args(item: GoldenItem) -> SearchKnowledgeArgs:
    # El agente no filtra por categoría: la tool no lo ofrece.
    allowed = {k: v for k, v in item.filters.items() if k in ("city", "doc_type")}
    return SearchKnowledgeArgs.model_validate(
        {"query": item.question, "language": item.language, **allowed}
    )


def is_hit(item: GoldenItem, documents: Sequence[str]) -> bool:
    best = max(item.relevance.values())
    return any(item.relevance.get(document) == best for document in documents)


async def search_with_filter(
    service: RetrievalService, args: SearchKnowledgeArgs, strategy: Strategy
) -> list[str]:
    """La tool antes del cambio: el idioma, un filtro más."""
    filters = args.model_dump(exclude={"query"}, exclude_none=True)
    request = RetrievalRequest(
        args.query, strategy=strategy, top_k=TOP_K, filters=filters, scope=CUSTOMER_SCOPE
    )
    return [document_of(r.record) for r in (await service.retrieve(request)).results]


async def measure(service: RetrievalService, engine: str, items: Sequence[GoldenItem]) -> list[Row]:
    rows: list[Row] = []
    for strategy in STRATEGIES:
        [tool] = build_knowledge_tools(service, top_k=TOP_K, strategy=strategy)
        for group in GROUPS:
            before = after = total = 0
            lost: list[str] = []
            for item in (i for i in items if group_of(i) == group):
                args = tool_args(item)
                old = is_hit(item, await search_with_filter(service, args, strategy))
                hits = await tool.handler(args, ToolContext(customer_id="eval"))
                new = is_hit(item, [hit.document_id for hit in hits])
                total, before, after = total + 1, before + old, after + new
                if old and not new:
                    lost.append(item.id)
            rows.append(Row(engine, strategy, group, total, before, after, lost))
    return rows


@asynccontextmanager
async def backend_for(
    engine: Engine,
    records: Sequence[VectorRecord],
    parents: Sequence[VectorRecord],
    embeddings: EmbeddingPort,
) -> AsyncIterator[RetrievalPort]:
    if engine == "native":
        yield LocalRetrieval(records, embeddings=embeddings, parents=parents)
    else:
        async with database_backend("pgvector", records, embeddings) as backend:
            yield backend


async def run_eval(
    engines: Sequence[Engine], embeddings: EmbeddingPort, *, backend: str, cost: Decimal | None
) -> LanguageReport:
    items = spanish_items()
    questions = [item.question for item in items]
    vectors = dict(zip(questions, await embed_as_queries(embeddings, questions), strict=True))
    frozen = FrozenEmbedding(vectors, embeddings.dimensions)
    records, parents = await load_synthetic(local_settings(CORPUS_PATH), embeddings)
    rows: list[Row] = []
    for engine in engines:
        async with backend_for(engine, records, parents, frozen) as store:
            rows.extend(await measure(RetrievalService(store), engine, items))
    return LanguageReport(backend, TOP_K, rows, None if cost is None else f"{cost:.6f}")


def check(report: LanguageReport) -> list[str]:
    """La preferencia no pierde aciertos en conjunto y arregla la híbrida de lo que no hay en es."""
    problems = []
    for row in report.rows:
        if row.strategy not in AGENT_STRATEGIES:
            continue
        name = f"{row.engine}/{row.strategy}/{row.group}"
        if row.hits_preference < row.hits_filter:
            problems.append(f"{name}: {row.hits_filter} -> {row.hits_preference} ({row.lost})")
        if row.group == GROUPS[0] and row.strategy == "hybrid" and not row.hits_preference:
            problems.append(f"{name}: sigue sin encontrar las fichas en inglés")
    return problems


def render_markdown(report: LanguageReport) -> str:
    lines = [
        "# Idioma del cliente en `search_knowledge`: filtro frente a preferencia",
        "",
        f"Embeddings `{report.embeddings}`, preguntas en español del golden, Hit@{report.top_k}.",
        "",
        "| Motor | Búsqueda | Preguntas | Con filtro | Con preferencia |",
        "|---|---|---|---|---|",
    ]
    for row in report.rows:
        better = row.hits_preference - row.hits_filter
        mark = "✅" if better > 0 else "❌" if better < 0 else "="
        lines.append(
            f"| {row.engine} | {row.strategy} | {row.group} | {row.hits_filter}/{row.questions} "
            f"| {row.hits_preference}/{row.questions} {mark} |"
        )
    lost = [f"- {r.engine}, {r.strategy}: {', '.join(r.lost)}" for r in report.rows if r.lost]
    if lost:
        lines += ["", "Acertaban con el filtro y ya no:", "", *lost]
    if report.cost_eur is not None:
        lines += ["", f"Coste estimado de los embeddings: {report.cost_eur.replace('.', ',')} €."]
    return "\n".join(lines) + "\n"


def write_report(report: LanguageReport, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    data = json.dumps(asdict(report), ensure_ascii=False, indent=2) + "\n"
    (out_dir / "language-preference.json").write_text(data, encoding="utf-8", newline="\n")
    path = out_dir / "language-preference.md"
    path.write_text(render_markdown(report), encoding="utf-8", newline="\n")
    return path


def estimated_cost(backend: CloudBackend, rate: ExchangeRate = DEFAULT_EXCHANGE_RATE) -> Decimal:
    """Cota alta, en euros: tres caracteres por token y margen para el solape de los fragmentos."""
    chars = len(CORPUS_PATH.read_text(encoding="utf-8")) * 2
    chars += sum(len(item.question) for item in spanish_items())
    usd = Decimal(chars // 3 + 1) * EMBEDDING_PRICE_PER_MILLION[backend] / Decimal(1_000_000)
    return rate.to_eur(usd)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", action="append", choices=get_args(Engine.__value__))
    parser.add_argument(
        "--embeddings", choices=["hashing", "azure", "bedrock", "gcp"], default="hashing"
    )
    parser.add_argument("--budget-eur", type=Decimal)
    parser.add_argument("--out", type=Path, default=REPORTS_DIR)
    parser.add_argument("--check", action="store_true", help="Sale con 1 si algo empeora")
    args = parser.parse_args()
    backend: Backend = args.embeddings
    cost: Decimal | None = None
    if backend != "hashing":
        if args.budget_eur is None:
            parser.error(f"--embeddings {backend} requiere --budget-eur (tiene coste)")
        from genaipocs_core.config import Settings

        cost = estimated_cost(backend, Settings().costs.exchange_rate())
        if cost > args.budget_eur:
            parser.error(f"Coste estimado {cost:.6f} € > {args.budget_eur} €")
    report = asyncio.run(
        run_eval(args.engine or ["native"], build_embeddings(backend), backend=backend, cost=cost)
    )
    print(render_markdown(report))
    print(f"Informe: {write_report(report, report_dir(args.out, backend))}")
    problems = check(report)
    for problem in problems:
        print(f"  FALLO {problem}")
    if args.check and problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
