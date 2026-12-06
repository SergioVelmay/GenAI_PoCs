"""Consola del equipo de operaciones sobre los casos del flujo asíncrono.

    uv run python -m orchestrator.cases list [--status pending_approval]
    uv run python -m orchestrator.cases approve case_eml_000004 --reviewer ops-ana
    uv run python -m orchestrator.cases reject case_eml_000007 --reviewer ops-ana --note "Tono"
    uv run python -m orchestrator.cases decide --notice aviso.json --approve --reviewer ops-ana

Aprobar ejecuta la acción congelada (reembolso por la API de ticketing, envío del email) sin
volver a llamar al LLM.

`decide` (9.P4) es el camino de la nube: no toca la base de datos, sino que devuelve la decisión
a la espera con SLA que abrió el aviso de `case.review_requests` (Workflows, Step Functions o
Durable Functions, según la forma del aviso); el dominio la aplica cuando vuelve por
`case.reviews`. `--notice -` lee el aviso de la entrada estándar.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from contextlib import AsyncExitStack
from pathlib import Path

from genaipocs_core.adapters.ticketing_http import HttpTicketingClient
from genaipocs_core.config import get_settings
from genaipocs_core.domain import CaseStatus
from harness.approvals import ApprovalService
from orchestrator.async_flow import CaseReviewService
from orchestrator.bootstrap import log_outbox, open_postgres_stores
from orchestrator.review import ReviewDecision, ReviewError
from orchestrator.review_callbacks import (
    Delivery,
    ReviewCallbackPort,
    ReviewNotice,
    notice_from_payload,
    open_review_callback,
)
from orchestrator.settings import OrchestratorSettings
from orchestrator.specialists import approval_registry_for


def read_notice(source: str) -> ReviewNotice:
    """El aviso tal cual llegó a operaciones (JSON), de un fichero o de la entrada estándar."""
    raw = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
    try:
        return notice_from_payload(json.loads(raw))
    except (json.JSONDecodeError, ValueError, AttributeError) as exc:
        raise SystemExit(f"Aviso no válido: {exc}") from None


async def deliver_decision(
    notice: ReviewNotice, decision: ReviewDecision, callback: ReviewCallbackPort
) -> str:
    """Entrega y explica el resultado. SystemExit si la espera ya no está abierta."""
    if await callback.deliver(notice, decision) is Delivery.NOT_WAITING:
        raise SystemExit(
            f"{notice.case_id}: la espera ya no está abierta en {notice.cloud} "
            "(plazo vencido o ya decidida); el caso sigue su curso en el dominio."
        )
    verdict = "aprobación entregada" if decision.approve else "rechazo entregado"
    return f"{notice.case_id}: {verdict} a la espera de {notice.cloud}."


async def main() -> None:
    parser = argparse.ArgumentParser(description="Casos de soporte (operaciones)")
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("list")
    listing.add_argument("--status", choices=[s.value for s in CaseStatus])
    for name in ("approve", "reject"):
        decide = sub.add_parser(name)
        decide.add_argument("case_id")
        decide.add_argument("--reviewer", required=True)
        decide.add_argument("--note", default="")
    remote = sub.add_parser("decide", help="Decidir en la nube a partir del aviso (9.P4)")
    remote.add_argument("--notice", required=True, help="Fichero JSON del aviso o - (stdin)")
    verdict = remote.add_mutually_exclusive_group(required=True)
    verdict.add_argument("--approve", action="store_true")
    verdict.add_argument("--reject", action="store_true")
    remote.add_argument("--reviewer", required=True)
    remote.add_argument("--note", default="")
    args = parser.parse_args()

    if args.command == "decide":
        notice = read_notice(args.notice)
        decision = ReviewDecision(args.reviewer, bool(args.approve), args.note)
        async with open_review_callback(notice.cloud, OrchestratorSettings()) as callback:
            print(await deliver_decision(notice, decision, callback))
        return

    settings = get_settings()
    async with AsyncExitStack() as stack:
        approvals, cases = await stack.enter_async_context(
            open_postgres_stores(settings, "orchestrator-cases")
        )
        if args.command == "list":
            status = CaseStatus(args.status) if args.status else None
            for case in await cases.list_cases(status=status):
                print(f"{case.case_id:<22} {case.specialist:<10} {case.status:<17} {case.email_id}")
            return
        ticketing = await stack.enter_async_context(
            HttpTicketingClient.from_settings(settings.ticketing_api)
        )
        # El resultado de la revisión va al outbox con el cambio de estado: lo publica el relay.
        service = CaseReviewService(
            cases, ApprovalService(approvals, approval_registry_for(ticketing, log_outbox))
        )
        try:
            case = await service.review(
                args.case_id,
                reviewer=args.reviewer,
                approve=args.command == "approve",
                note=args.note,
            )
        except ReviewError as exc:
            raise SystemExit(str(exc)) from None
        print(f"{case.case_id}: {case.status} ({', '.join(case.guardrails)})")


if __name__ == "__main__":
    asyncio.run(main())
