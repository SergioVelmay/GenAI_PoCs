"""Function App del barrido de costes (fase 14 A.9; Terraform en `sweeper.tf`).

Solo conecta el disparador: la lógica está en `cloud_sweeper` y se prueba sin host.

- `sweep` (temporizador, `SWEEPER_SCHEDULE`; cada hora por defecto): borra lo efímero caducado
  y, si el gasto del presupuesto pasa de `SWEEPER__KILL_RATIO`, toda la capa efímera. Con
  `SWEEPER__APPLY=false` solo deja en el log lo que borraría. Con App Configuration (14 A.11), el
  feature flag `sweeper-apply` manda sobre `SWEEPER__APPLY` y se cambia sin redesplegar.

Para lanzarlo a mano (prueba): `POST /admin/functions/sweep` con la clave maestra.
"""

from __future__ import annotations

import json
import logging
import os

import azure.functions as func

from cloud_sweeper.runner import run_from_env

app = func.FunctionApp()
# httpx registra cada petición con su URL completa (lleva el ID de la suscripción): fuera del log.
logging.getLogger("httpx").setLevel(logging.WARNING)


@app.function_name("sweep")
@app.timer_trigger(arg_name="timer", schedule="%SWEEPER_SCHEDULE%", run_on_startup=False)
def sweep_timer(timer: func.TimerRequest) -> None:
    report = run_from_env(os.environ)
    # Una línea JSON por ejecución: se consulta en App Insights (traces, message has "sweeper").
    logging.info("sweeper %s", json.dumps(report.summary(), ensure_ascii=False))
    if report.refused:
        logging.warning("sweeper: borrados rechazados %s", sorted(report.refused))
