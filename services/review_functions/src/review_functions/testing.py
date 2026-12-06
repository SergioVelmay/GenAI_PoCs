"""Dobles para probar la espera sin el host de Functions ni el backend de Durable.

`run_case_review` hace lo que el *runtime* de Durable con el generador del orquestador: le
devuelve el resultado de cada tarea que cede. Así se recorren el camino de la decisión y el del
SLA de forma determinista, en milisegundos.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from review_functions.orchestration import CaseToReview, DurableTask, case_review


@dataclass
class FakeTask:
    kind: str
    name: str = ""
    input: Any = None
    result: Any = None
    children: list[DurableTask] = field(default_factory=list)


@dataclass
class FakeTimer(FakeTask):
    fire_at: datetime | None = None
    cancelled: bool = False

    def cancel(self) -> None:
        self.cancelled = True


@dataclass
class FakeReviewContext:
    case: CaseToReview
    now: datetime
    activities: list[FakeTask] = field(default_factory=list)
    timers: list[FakeTimer] = field(default_factory=list)
    events: list[FakeTask] = field(default_factory=list)

    @property
    def current_utc_datetime(self) -> datetime:
        return self.now

    def get_input(self) -> Any:
        return dict(self.case)

    def call_activity(self, name: str, input_: Any = None) -> FakeTask:
        task = FakeTask("activity", name, input_)
        self.activities.append(task)
        return task

    def wait_for_external_event(self, name: str) -> FakeTask:
        task = FakeTask("event", name)
        self.events.append(task)
        return task

    def create_timer(self, fire_at: datetime) -> FakeTimer:
        timer = FakeTimer("timer", fire_at=fire_at)
        self.timers.append(timer)
        return timer

    def task_any(self, activities: list[DurableTask]) -> FakeTask:
        return FakeTask("any", children=list(activities))


def run_case_review(
    context: FakeReviewContext, *, winner: Literal["decision", "timer"], decision: Any = None
) -> str:
    """Recorre el orquestador: el aviso se completa, gana la decisión (con `decision` como datos
    del evento) o el temporizador, y se publica el resultado. Devuelve lo que devuelve."""
    generator = case_review(context)
    task = next(generator)
    while True:
        if isinstance(task, FakeTask) and task.kind == "any":
            [event, timer] = task.children
            chosen = event if winner == "decision" else timer
            if winner == "decision":
                chosen.result = decision
            value: Any = chosen
        else:
            value = None
        try:
            task = generator.send(value)
        except StopIteration as stop:
            return str(stop.value)
