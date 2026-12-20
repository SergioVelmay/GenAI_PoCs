"""Servicio HTTP del barrido en Cloud Run (fase 15.2): dos disparadores, una sola regla.

- `POST /run`: Cloud Scheduler, cada hora. Sin dato de gasto (la Budget API no lo da): solo borra
  lo efímero caducado.
- `POST /pubsub`: suscripción push al topic de los avisos del presupuesto. Trae el gasto del
  periodo; si es del presupuesto de la fase y pasa del umbral, cae toda la capa efímera.

Sin framework (solo la biblioteca estándar): el paquete debe ser pequeño, como el de Functions. La
autenticación la hace Cloud Run (sin acceso público; Scheduler y Pub/Sub llaman con un token OIDC
de una cuenta con `roles/run.invoker`), así que aquí no se valida el token.

Despliegue (15.2): Cloud Run functions desde el código fuente (`gcp/main.py` → `function_entry`,
con el Functions Framework que pone el runtime). En un contenedor propio o en local:
`python -m cloud_sweeper.gcp_http` (escucha en `$PORT`).
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable, Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Protocol

import httpx

from cloud_sweeper.config import SweeperConfig
from cloud_sweeper.gcp import budget_from_push
from cloud_sweeper.runner import run_from_env
from cloud_sweeper.sweep import SweepReport

logger = logging.getLogger("cloud_sweeper")

Runner = Callable[..., SweepReport]


def handle(
    path: str,
    body: bytes,
    env: Mapping[str, str],
    *,
    run: Runner = run_from_env,
) -> tuple[int, dict[str, Any]]:
    """Decide la respuesta de una petición; sin servidor, para probarlo sin red."""
    if path == "/run":
        return _sweep(run, env)
    if path == "/pubsub":
        try:
            envelope = json.loads(body)
            budget = budget_from_push(SweeperConfig.from_env(env), envelope)
        except (ValueError, KeyError, TypeError) as error:
            # Se confirma igual (2xx): un mensaje mal formado reintentado no se arregla solo.
            logger.error("sweeper: aviso de presupuesto ilegible (%s)", type(error).__name__)
            return 204, {}
        if budget.spend_ratio() is None:
            return 204, {}  # otro presupuesto (el mensual): no decide el barrido
        return _sweep(run, env, budget=budget)
    return 404, {"error": "ruta desconocida"}


def _sweep(run: Runner, env: Mapping[str, str], **kwargs: Any) -> tuple[int, dict[str, Any]]:
    try:
        report = run(env, **kwargs)
    except httpx.HTTPError as error:
        # 5xx: Scheduler lo apunta como fallo y Pub/Sub reintenta el aviso.
        logger.error("sweeper: fallo de la API de GCP (%s)", type(error).__name__)
        return 502, {"error": type(error).__name__}
    summary = report.summary()
    logger.info("sweeper: %s", json.dumps(summary, ensure_ascii=False))
    return 200, summary


class FunctionRequest(Protocol):
    """Lo que se usa del `flask.Request` del Functions Framework."""

    path: str

    def get_data(self) -> bytes: ...


def function_entry(request: FunctionRequest) -> tuple[str, int, dict[str, str]]:
    """Punto de entrada de Cloud Run functions: (cuerpo, estado, cabeceras), como en Flask."""
    status, payload = handle(request.path, request.get_data(), os.environ)
    body = json.dumps(payload, ensure_ascii=False) if payload else ""
    return body, status, {"Content-Type": "application/json"}


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        status, payload = handle(self.path, self.rfile.read(length), os.environ)
        data = json.dumps(payload, ensure_ascii=False).encode() if payload else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: Any) -> None:
        logger.debug(format, *args)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # Cloud Run exige escuchar en todas las interfaces del contenedor; en local, `HOST=127.0.0.1`.
    host = os.environ.get("HOST", "0.0.0.0")
    server = ThreadingHTTPServer((host, int(os.environ.get("PORT", "8080"))), _Handler)
    server.serve_forever()


if __name__ == "__main__":
    main()
