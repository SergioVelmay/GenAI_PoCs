"""Levantar de nuevo la capa efímera midiendo cada paso (fase 14 A.10).

Lee un runbook YAML (`infra/runbooks/<nube>-rehydrate.yaml`) y ejecuta sus pasos en orden con el
tiempo de cada uno: el RTO de volver a tener la nube lista después de borrar lo de pago.

Tipos de paso:
- `manual`: lo hace una persona y el runner espera (el `terraform apply` siempre: un `apply` cada
  vez, revisado y en primer plano, regla 7). Con `--apply-log`, el tiempo de cada recurso sale de
  las líneas «Creation complete after 5m12s» del log del `apply`.
- `run`: un comando; falla el paso si sale con código distinto de 0.
- `background`: arranca un proceso (un worker) que se para al terminar el `wait` siguiente.
- `wait`: repite `until` cada `every_s` segundos hasta que sale con 0 o pasa `timeout_s`.

Uso:
    uv run python scripts/rehydrate.py infra/runbooks/azure-rehydrate.yaml             # plan
    export APP_CONFIG__ENDPOINT=$(terraform -chdir=infra/terraform/azure output -raw \\
        app_config_endpoint)
    uv run python scripts/rehydrate.py infra/runbooks/azure-rehydrate.yaml --apply \\
        --apply-log .tmp/apply-rehydrate.log --report .tmp/rehydrate.md

Sin `--apply` solo enseña los pasos (coste 0). Desde la 14 A.11 los comandos leen el entorno de
App Configuration (`APP_CONFIG__ENDPOINT`, que heredan del runner); `--env-file` queda para lo que
no esté en el almacén (líneas `export CLAVE=valor` o `CLAVE=valor`) y nunca se imprime.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

import yaml

Kind = Literal["manual", "run", "background", "wait"]
KINDS: tuple[Kind, ...] = ("manual", "run", "background", "wait")

_CREATED = re.compile(
    r"^(?P<address>[\w.\-\[\]\"]+): Creation complete after (?P<duration>(?:\d+h)?(?:\d+m)?\d+s)"
)
_DURATION = re.compile(r"(?:(?P<h>\d+)h)?(?:(?P<m>\d+)m)?(?P<s>\d+)s")


@dataclass(frozen=True, slots=True)
class Step:
    name: str
    kind: Kind
    run: str = ""
    until: str = ""
    every_s: int = 15
    timeout_s: int = 1800
    note: str = ""


@dataclass(slots=True)
class StepResult:
    name: str
    kind: Kind
    seconds: float
    ok: bool
    detail: str = ""


@dataclass(slots=True)
class Report:
    runbook: str
    steps: list[StepResult] = field(default_factory=list)
    resources: dict[str, int] = field(default_factory=dict)

    @property
    def total_seconds(self) -> float:
        return sum(s.seconds for s in self.steps)

    def markdown(self) -> str:
        lines = [
            f"# Levantar de nuevo: {self.runbook}",
            "",
            "| Paso | Tipo | Tiempo (s) | Resultado |",
            "|---|---|---:|---|",
        ]
        for s in self.steps:
            icon = "✅" if s.ok else "❌"
            lines.append(f"| {s.name} | {s.kind} | {_n(s.seconds)} | {icon} {s.detail} |")
        lines.append(f"| **Total** | | **{_n(self.total_seconds)}** | |")
        if self.resources:
            lines += ["", "| Recurso (`terraform apply`) | Creación (s) |", "|---|---:|"]
            for address, seconds in sorted(self.resources.items(), key=lambda kv: -kv[1]):
                lines.append(f"| `{address}` | {_n(seconds)} |")
        return "\n".join(lines) + "\n"


def _n(value: float) -> str:
    """Entero con punto de miles, como en los docs (1.234)."""
    return f"{value:,.0f}".replace(",", ".")


def load_runbook(path: Path) -> list[Step]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    steps = [Step(**raw) for raw in data["steps"]]
    names = [s.name for s in steps]
    if len(set(names)) != len(names):
        raise ValueError("nombres de paso repetidos")
    for i, step in enumerate(steps):
        if step.kind not in KINDS:
            raise ValueError(f"{step.name}: tipo desconocido {step.kind!r}")
        if step.kind in ("run", "background") and not step.run:
            raise ValueError(f"{step.name}: falta `run`")
        if step.kind == "wait" and not step.until:
            raise ValueError(f"{step.name}: falta `until`")
        if step.kind == "background" and not any(s.kind == "wait" for s in steps[i + 1 :]):
            raise ValueError(f"{step.name}: un proceso en segundo plano necesita un `wait` después")
    return steps


def parse_duration(text: str) -> int:
    match = _DURATION.fullmatch(text)
    if not match:
        raise ValueError(text)
    return int(match["h"] or 0) * 3600 + int(match["m"] or 0) * 60 + int(match["s"])


def parse_apply_log(text: str) -> dict[str, int]:
    """Segundos de creación por recurso, de la salida de `terraform apply`."""
    created: dict[str, int] = {}
    for line in text.splitlines():
        match = _CREATED.match(line.strip())
        if match:
            created[match["address"]] = parse_duration(match["duration"])
    return created


def read_env_file(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = line.removeprefix("export ").strip()
        key, sep, value = line.partition("=")
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        parts = shlex.split(value, comments=True, posix=True)
        env[key] = parts[0] if parts else ""
    return env


Runner = Callable[[str, Mapping[str, str]], int]
Starter = Callable[[str, Mapping[str, str]], subprocess.Popen[bytes]]


def _bash(command: str) -> list[str]:
    # Siempre bash (Git Bash en Windows): los pasos usan `VAR=valor comando` y `&&`, que cmd.exe
    # no entiende.
    return [shutil.which("bash") or "bash", "-c", command]


def _run(command: str, env: Mapping[str, str]) -> int:
    return subprocess.run(_bash(command), env=dict(env), check=False).returncode


def _start(command: str, env: Mapping[str, str]) -> subprocess.Popen[bytes]:
    # Grupo propio en POSIX para poder parar el árbol entero (ver `_stop`).
    return subprocess.Popen(
        _bash(command), env=dict(env), start_new_session=sys.platform != "win32"
    )


def _stop(process: subprocess.Popen[bytes]) -> None:
    """Para el worker con todo su árbol: bash → uv → python.

    `terminate()` solo mata `bash`, y `uv` y el `python` del worker siguen consumiendo la cola
    (14 A.10, medido el 13-12-2026: el worker de AI Search se quedó con la carga de pgvector).
    """
    if process.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False
        )
    else:
        os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=30)
    except subprocess.TimeoutExpired:
        process.kill()


def execute(
    steps: Sequence[Step],
    *,
    env: Mapping[str, str],
    runbook: str,
    run: Runner = _run,
    start: Starter = _start,
    stop: Callable[[subprocess.Popen[bytes]], None] = _stop,
    confirm: Callable[[Step], None] = lambda step: None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> Report:
    report = Report(runbook=runbook)
    background: list[subprocess.Popen[bytes]] = []
    try:
        for step in steps:
            started = clock()
            ok, detail = True, ""
            if step.kind == "manual":
                confirm(step)
            elif step.kind == "run":
                code = run(step.run, env)
                ok, detail = code == 0, f"código {code}"
            elif step.kind == "background":
                background.append(start(step.run, env))
                detail = "arrancado"
            else:
                deadline = started + step.timeout_s
                attempts = 0
                while True:
                    attempts += 1
                    if run(step.until, env) == 0:
                        detail = f"{attempts} comprobaciones"
                        break
                    if clock() >= deadline:
                        ok, detail = False, f"sin terminar tras {step.timeout_s} s"
                        break
                    sleep(step.every_s)
                for process in background:
                    stop(process)
                background.clear()
            report.steps.append(StepResult(step.name, step.kind, clock() - started, ok, detail))
            if not ok:
                break
    finally:
        for process in background:
            stop(process)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runbook", type=Path)
    parser.add_argument("--apply", action="store_true", help="ejecuta (sin él, solo el plan)")
    parser.add_argument("--env-file", type=Path, help="entorno de los comandos (no se imprime)")
    parser.add_argument("--apply-log", type=Path, help="log de `terraform apply` (tiempos)")
    parser.add_argument("--report", type=Path, help="informe Markdown (y .json al lado)")
    args = parser.parse_args(argv)

    steps = load_runbook(args.runbook)
    if not args.apply:
        for i, step in enumerate(steps, 1):
            what = step.run or step.until or step.note
            print(f"{i:>2}. [{step.kind}] {step.name}: {what}")
        return 0

    env = {**os.environ, **(read_env_file(args.env_file) if args.env_file else {})}

    def confirm(step: Step) -> None:
        print(f"\n== {step.name} ==\n{step.note}")
        input("Pulsa Enter cuando esté hecho: ")

    report = execute(steps, env=env, runbook=args.runbook.name, confirm=confirm)
    if args.apply_log and args.apply_log.exists():
        report.resources = parse_apply_log(args.apply_log.read_text(encoding="utf-8"))
    print(report.markdown())
    if args.report:
        args.report.write_text(report.markdown(), encoding="utf-8")
        args.report.with_suffix(".json").write_text(
            json.dumps(asdict(report), ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return 0 if all(s.ok for s in report.steps) else 1


if __name__ == "__main__":
    sys.exit(main())
