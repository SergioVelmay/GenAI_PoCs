"""Adaptador de OpenTelemetry para el puerto de telemetría (fase 11).

El proceso exporta por OTLP/HTTP a **un** collector y no sabe nada de los backends: el collector
reparte a Jaeger, Prometheus y Langfuse en local, y a App Insights (Azure Monitor) o X-Ray /
CloudWatch (ADOT) en la nube. Cambiar de backend es cambiar la configuración del collector, no
el código.

El proveedor se registra también como global de OTel para que las instrumentaciones de terceros
(FastAPI, httpx, MAF, Strands) cuelguen sus spans de la misma traza.
"""

from __future__ import annotations

import os
import traceback
from collections.abc import Iterator, MutableMapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from typing import TYPE_CHECKING, Any, Literal

from opentelemetry import _logs, metrics, propagate, trace
from opentelemetry.sdk._logs import LoggerProvider, ReadableLogRecord
from opentelemetry.sdk._logs.export import (
    BatchLogRecordProcessor,
    ConsoleLogRecordExporter,
    InMemoryLogRecordExporter,
    LogRecordExporter,
    SimpleLogRecordProcessor,
)
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    ConsoleMetricExporter,
    InMemoryMetricReader,
    MetricReader,
    PeriodicExportingMetricReader,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from opentelemetry.trace import Status, StatusCode

from genaipocs_core.application.telemetry import (
    Redactor,
    configure_logging,
    current_agent,
    genai,
    get_telemetry,
    redact_text,
    set_telemetry,
)
from genaipocs_core.application.telemetry import metrics as cost_metrics
from genaipocs_core.config import Settings, TelemetrySettings
from genaipocs_core.ports.telemetry import (
    Attributes,
    AttributeValue,
    CounterPort,
    GaugePort,
    HistogramPort,
    SpanKind,
    SpanPort,
    TelemetryPort,
    TraceCarrier,
    TraceIds,
)

if TYPE_CHECKING:
    from fastapi import FastAPI

_KINDS = {
    SpanKind.INTERNAL: trace.SpanKind.INTERNAL,
    SpanKind.SERVER: trace.SpanKind.SERVER,
    SpanKind.CLIENT: trace.SpanKind.CLIENT,
    SpanKind.PRODUCER: trace.SpanKind.PRODUCER,
    SpanKind.CONSUMER: trace.SpanKind.CONSUMER,
}
INSTRUMENTATION_SCOPE = "genaipocs"
PROBES = "/health,/ready"
# Un span por cada `receive`/`send` del ASGI: en un stream SSE serían cientos por petición.
QUIET_SPANS: list[Literal["receive", "send"]] = ["receive", "send"]


# `Any`: el `AttributeValue` de OTel es una variable `Union`, no un alias que mypy acepte.
def _value(value: AttributeValue) -> Any:
    if isinstance(value, str | bool | int | float):
        return value
    return list(value)


def _attributes(attributes: Attributes | None) -> dict[str, Any]:
    return {key: _value(value) for key, value in (attributes or {}).items()}


def _links(carriers: Sequence[TraceCarrier]) -> list[trace.Link]:
    links = []
    for carrier in carriers:
        context = trace.get_current_span(propagate.extract(dict(carrier))).get_span_context()
        if context.is_valid:
            links.append(trace.Link(context))
    return links


class OTelSpan:
    def __init__(self, span: trace.Span, redact: Redactor) -> None:
        self._span = span
        self._redact = redact

    def set_attribute(self, key: str, value: AttributeValue) -> None:
        self._span.set_attribute(key, _value(value))

    def set_attributes(self, attributes: Attributes) -> None:
        self._span.set_attributes(_attributes(attributes))

    def update_name(self, name: str) -> None:
        self._span.update_name(name)

    def add_event(self, name: str, attributes: Attributes | None = None) -> None:
        self._span.add_event(name, _attributes(attributes))

    def record_error(self, error: BaseException) -> None:
        # Como `record_exception`, pero con el mensaje y la pila redactados: un error de
        # validación puede llevar el email o el teléfono que venía en la petición.
        error_type = type(error).__name__
        stack = "".join(traceback.format_exception(error))
        self._span.add_event(
            "exception",
            {
                "exception.type": error_type,
                "exception.message": self._redact(str(error)),
                "exception.stacktrace": self._redact(stack),
            },
        )
        self._span.set_status(Status(StatusCode.ERROR, error_type))

    def mark_error(self, error_type: str) -> None:
        self._span.set_attribute("error.type", error_type)
        self._span.set_status(Status(StatusCode.ERROR, error_type))

    def end(self) -> None:
        self._span.end()


class _Counter:
    def __init__(self, instrument: metrics.Counter) -> None:
        self._instrument = instrument

    def add(self, amount: float, attributes: Attributes | None = None) -> None:
        self._instrument.add(amount, _attributes(attributes))


class _Histogram:
    def __init__(self, instrument: metrics.Histogram) -> None:
        self._instrument = instrument

    def record(self, value: float, attributes: Attributes | None = None) -> None:
        self._instrument.record(value, _attributes(attributes))


class _Gauge:
    def __init__(self, instrument: metrics._Gauge) -> None:
        self._instrument = instrument

    def set(self, value: float, attributes: Attributes | None = None) -> None:
        self._instrument.set(value, _attributes(attributes))


class OTelTelemetry:
    def __init__(
        self,
        tracer: trace.Tracer,
        *,
        meter: metrics.Meter | None = None,
        redact: Redactor = redact_text,
        capture_content: bool = False,
        evaluation: _logs.Logger | None = None,
        eval_agent: str = "",
    ) -> None:
        self._tracer = tracer
        self._meter = meter or metrics.NoOpMeter(INSTRUMENTATION_SCOPE)
        self._redact = redact
        self._capture_content = capture_content
        # Canal de evaluación (12.P6): logger del scope `genaipocs.evaluation` y agente evaluado.
        self._evaluation = evaluation if eval_agent else None
        self._eval_agent = eval_agent
        # Un instrumento por nombre: OTel avisa si se crea dos veces con otra descripción.
        self._instruments: dict[str, Any] = {}

    def counter(self, name: str, *, unit: str, description: str) -> CounterPort:
        if name not in self._instruments:
            self._instruments[name] = _Counter(
                self._meter.create_counter(name, unit=unit, description=description)
            )
        instrument: CounterPort = self._instruments[name]
        return instrument

    def histogram(
        self,
        name: str,
        *,
        unit: str,
        description: str,
        boundaries: Sequence[float] | None = None,
    ) -> HistogramPort:
        if name not in self._instruments:
            self._instruments[name] = _Histogram(
                self._meter.create_histogram(
                    name,
                    unit=unit,
                    description=description,
                    # Los cubos por defecto de OTel van en ms (0-10 000): en segundos, todo
                    # caería en los dos primeros y no habría percentiles útiles.
                    explicit_bucket_boundaries_advisory=list(boundaries) if boundaries else None,
                )
            )
        instrument: HistogramPort = self._instruments[name]
        return instrument

    def gauge(self, name: str, *, unit: str, description: str) -> GaugePort:
        if name not in self._instruments:
            self._instruments[name] = _Gauge(
                self._meter.create_gauge(name, unit=unit, description=description)
            )
        instrument: GaugePort = self._instruments[name]
        return instrument

    def span(
        self,
        name: str,
        *,
        kind: SpanKind = SpanKind.INTERNAL,
        attributes: Attributes | None = None,
        parent: TraceCarrier | None = None,
        links: Sequence[TraceCarrier] = (),
    ) -> AbstractContextManager[SpanPort]:
        return self._current_span(name, kind, attributes, parent, links)

    @contextmanager
    def _current_span(
        self,
        name: str,
        kind: SpanKind,
        attributes: Attributes | None,
        parent: TraceCarrier | None,
        links: Sequence[TraceCarrier],
    ) -> Iterator[SpanPort]:
        # Un carrier vacío o inválido (mensaje de antes de la fase 11) no rompe nada: el span
        # empieza una traza nueva.
        context = propagate.extract(dict(parent)) if parent else None
        with self._tracer.start_as_current_span(
            name,
            context=context,
            kind=_KINDS[kind],
            attributes=_attributes(attributes),
            links=_links(links),
            record_exception=False,
            set_status_on_exception=False,
        ) as raw:
            span = OTelSpan(raw, self._redact)
            try:
                yield span
            except BaseException as exc:
                span.record_error(exc)
                raise

    def start_span(
        self,
        name: str,
        *,
        kind: SpanKind = SpanKind.INTERNAL,
        attributes: Attributes | None = None,
    ) -> SpanPort:
        raw = self._tracer.start_span(name, kind=_KINDS[kind], attributes=_attributes(attributes))
        return OTelSpan(raw, self._redact)

    def current_ids(self) -> TraceIds | None:
        context = trace.get_current_span().get_span_context()
        if not context.is_valid:
            return None
        return TraceIds(
            trace_id=trace.format_trace_id(context.trace_id),
            span_id=trace.format_span_id(context.span_id),
            sampled=context.trace_flags.sampled,
        )

    def inject(self) -> dict[str, str]:
        carrier: dict[str, str] = {}
        propagate.inject(carrier)
        return carrier

    def current_span(self) -> SpanPort:
        return OTelSpan(trace.get_current_span(), self._redact)

    def content(self, text: str) -> str | None:
        return self._redact(text) if self._capture_content else None

    def evaluating(self) -> bool:
        return self._evaluation is not None and current_agent() == self._eval_agent

    def evaluation_event(
        self, span: SpanPort, *, model: str, input_messages: str, output_messages: str
    ) -> None:
        """Registro de log (no atributo del span) con el contexto del `chat`: el backend lo une a
        la traza por `trace_id`/`span_id`, y el collector lo separa por su scope."""
        # Sin volver a mirar el agente: quien llama lo decidió con `evaluating()` al empezar.
        if self._evaluation is None:
            return
        raw = span._span if isinstance(span, OTelSpan) else trace.get_current_span()
        self._evaluation.emit(
            event_name=genai.INFERENCE_DETAILS_EVENT,
            context=trace.set_span_in_context(raw),
            attributes={
                genai.OPERATION_NAME: genai.GenAIOperation.CHAT.value,
                genai.REQUEST_MODEL: model,
                genai.AGENT_NAME: self._eval_agent,
                genai.INPUT_MESSAGES: self._redact(input_messages),
                genai.OUTPUT_MESSAGES: self._redact(output_messages),
            },
        )


def _service_version() -> str:
    try:
        return version("genaipocs-core")
    except PackageNotFoundError:  # pragma: no cover - siempre instalado en el monorepo
        return "0.0.0"


def _resource(settings: TelemetrySettings, service_name: str, environment: str) -> Resource:
    return Resource.create(
        {
            "service.name": settings.service_name or service_name,
            "service.namespace": "genaipocs",
            "service.version": _service_version(),
            "deployment.environment.name": environment,
        }
    )


def build_meter_provider(
    settings: TelemetrySettings,
    *,
    service_name: str,
    environment: str,
    readers: Sequence[MetricReader] | None = None,
) -> MeterProvider:
    """Métricas con el mismo recurso que las trazas, exportadas cada `metrics_interval_seconds`.

    Temporalidad acumulativa (la de Prometheus): cada envío lleva el total desde el arranque y
    la tasa la calcula el backend con `rate()`. Si se pierde un envío no se pierde la cuenta.
    """
    if readers is None:
        readers = _configured_readers(settings)
    return MeterProvider(
        resource=_resource(settings, service_name, environment), metric_readers=list(readers)
    )


def _configured_readers(settings: TelemetrySettings) -> list[MetricReader]:
    interval = int(settings.metrics_interval_seconds * 1000)
    if settings.exporter == "console":
        return [PeriodicExportingMetricReader(ConsoleMetricExporter(), interval)]
    if settings.exporter == "otlp":
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter

        exporter = OTLPMetricExporter(endpoint=f"{settings.otlp_endpoint.rstrip('/')}/v1/metrics")
        return [PeriodicExportingMetricReader(exporter, interval)]
    return []


def build_tracer_provider(
    settings: TelemetrySettings,
    *,
    service_name: str,
    environment: str,
    exporters: Sequence[SpanExporter] | None = None,
) -> TracerProvider:
    """Proveedor con el recurso del servicio, muestreo en la cabeza y exportación por lotes.

    `exporters` sustituye a los de la configuración (tests con `InMemorySpanExporter`).
    """
    provider = TracerProvider(
        resource=_resource(settings, service_name, environment),
        sampler=ParentBased(TraceIdRatioBased(settings.sample_ratio)),
    )
    if exporters is None:
        exporters = _configured_exporters(settings)
    for exporter in exporters:
        provider.add_span_processor(BatchSpanProcessor(exporter))
    return provider


def _configured_exporters(settings: TelemetrySettings) -> list[SpanExporter]:
    if settings.exporter == "console":
        return [ConsoleSpanExporter()]
    if settings.exporter == "otlp":
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        return [OTLPSpanExporter(endpoint=f"{settings.otlp_endpoint.rstrip('/')}/v1/traces")]
    return []


def build_evaluation_provider(
    settings: TelemetrySettings,
    *,
    service_name: str,
    environment: str,
    exporters: Sequence[LogRecordExporter] | None = None,
) -> LoggerProvider:
    """Logs del canal de evaluación (12.P6), con el mismo recurso que las trazas.

    No se fija como proveedor global: solo lo usa `OTelTelemetry.evaluation_event`, así que por
    este canal no puede colarse ningún otro log (ni el de un framework con contenido).
    """
    provider = LoggerProvider(resource=_resource(settings, service_name, environment))
    if exporters is None:
        exporters = _configured_log_exporters(settings)
    for exporter in exporters:
        provider.add_log_record_processor(BatchLogRecordProcessor(exporter))
    return provider


def _configured_log_exporters(settings: TelemetrySettings) -> list[LogRecordExporter]:
    if settings.exporter == "console":
        return [ConsoleLogRecordExporter()]
    if settings.exporter == "otlp":
        from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter

        return [OTLPLogExporter(endpoint=f"{settings.otlp_endpoint.rstrip('/')}/v1/logs")]
    return []


# El del proceso, para vaciarlo al parar (`shutdown_telemetry`).
_evaluation_provider: LoggerProvider | None = None


def _evaluation_logger(
    settings: TelemetrySettings, *, service_name: str, environment: str
) -> _logs.Logger | None:
    global _evaluation_provider
    if not settings.eval_agent:
        return None
    if _evaluation_provider is None:
        _evaluation_provider = build_evaluation_provider(
            settings, service_name=service_name, environment=environment
        )
    return _evaluation_provider.get_logger(genai.EVALUATION_SCOPE)


# Fase 11.G3: los frameworks de agentes también usan el proveedor global de OTel y emiten sus
# propios spans (ADK: `gcp.vertex.agent`; Strands: `strands.telemetry.tracer`). El contenido de un
# turno solo sale por nuestros spans, redactado y con TELEMETRY__CAPTURE_CONTENT=true: el de los
# frameworks se apaga siempre, porque no pasa por nuestro redactor.
FRAMEWORK_SCOPES = ("gcp.vertex.agent", "strands.telemetry.tracer")
FRAMEWORK_CONTENT_OFF = {
    # ADK: contenido en sus atributos `gcp.vertex.agent.*` (por defecto, true).
    "ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS": "false",
    # Convención GenAI de OTel (ADK con la convención experimental, instrumentaciones genéricas).
    "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "NO_CONTENT",
}


# Strands emite el contenido en eventos del span (`gen_ai.user.message`, `gen_ai.choice`...) y solo
# lo redacta con este token en OTEL_SEMCONV_STABILITY_OPT_IN; vacío = "redactar todo lo sensible".
STRANDS_REDACT_ALL = "gen_ai_unredacted_attributes="
SEMCONV_OPT_IN = "OTEL_SEMCONV_STABILITY_OPT_IN"


def silence_framework_content(environ: MutableMapping[str, str] | None = None) -> None:
    """Apaga el contenido de los spans de los frameworks. ADK lo lee al crear cada invocación y
    Strands al crear su tracer (el primer agente): basta con fijarlo al arrancar.

    `OTEL_SEMCONV_STABILITY_OPT_IN` es una lista que comparten otras instrumentaciones (HTTP,
    bases de datos): se conserva lo que haya y solo se sustituye la lista de no redactados."""
    env = os.environ if environ is None else environ
    env.update(FRAMEWORK_CONTENT_OFF)
    tokens = [
        token.strip()
        for token in env.get(SEMCONV_OPT_IN, "").split(",")
        if token.strip() and not token.strip().startswith(STRANDS_REDACT_ALL)
    ]
    env[SEMCONV_OPT_IN] = ",".join([*tokens, STRANDS_REDACT_ALL])


def configure_telemetry(
    settings: Settings,
    *,
    service_name: str,
    redact: Redactor = redact_text,
) -> TelemetryPort:
    """Arranque de un servicio: fija la telemetría global (de OTel y la nuestra) y la devuelve.

    Con `TELEMETRY__EXPORTER=none` (por defecto) no se toca nada: se queda la que hubiera
    (`NullTelemetry`, o la de un test que graba spans en memoria).
    """
    if settings.telemetry.exporter == "none":
        return get_telemetry()
    silence_framework_content()
    # OTel solo admite fijar el proveedor global una vez por proceso: si ya hay uno (dos apps
    # en el mismo proceso), se reutiliza.
    current = trace.get_tracer_provider()
    if isinstance(current, TracerProvider):
        provider = current
    else:
        provider = build_tracer_provider(
            settings.telemetry, service_name=service_name, environment=settings.environment
        )
        trace.set_tracer_provider(provider)
    current_meters = metrics.get_meter_provider()
    if isinstance(current_meters, MeterProvider):
        meters = current_meters
    else:
        meters = build_meter_provider(
            settings.telemetry, service_name=service_name, environment=settings.environment
        )
        metrics.set_meter_provider(meters)
    telemetry = OTelTelemetry(
        provider.get_tracer(INSTRUMENTATION_SCOPE),
        meter=meters.get_meter(INSTRUMENTATION_SCOPE),
        redact=redact,
        capture_content=settings.telemetry.capture_content,
        evaluation=_evaluation_logger(
            settings.telemetry, service_name=service_name, environment=settings.environment
        ),
        eval_agent=settings.telemetry.eval_agent,
    )
    cost_metrics.set_exchange_rate(settings.costs.exchange_rate())
    set_telemetry(telemetry)
    return telemetry


def setup_observability(
    settings: Settings,
    *,
    service_name: str,
    redact: Redactor = redact_text,
) -> TelemetryPort:
    """Todo lo de un proceso: telemetría, logs JSON (si se piden) y propagación por httpx.

    Con la configuración por defecto (`none` y logs de texto) no toca nada: los tests y los
    scripts siguen como estaban.
    """
    if settings.telemetry.log_format != "text":
        configure_logging(
            service=settings.telemetry.service_name or service_name,
            log_format=settings.telemetry.log_format,
            level=settings.telemetry.log_level,
            redact=redact,
            gcp_project=settings.gcp.project,
        )
    telemetry = configure_telemetry(settings, service_name=service_name, redact=redact)
    if settings.telemetry.exporter != "none":
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

        # Cada petición saliente (MCP, A2A, ticketing) lleva `traceparent` y tiene su span.
        instrumentor = HTTPXClientInstrumentor()
        if not instrumentor.is_instrumented_by_opentelemetry:
            instrumentor.instrument()
    return telemetry


def instrument_fastapi(app: FastAPI, settings: Settings) -> None:
    """Span SERVER por petición (con la ruta, no la URL) y lectura del `traceparent` entrante.

    Sin sondas: `/health` y `/ready` se llaman cada pocos segundos y solo meterían ruido.
    """
    if settings.telemetry.exporter == "none":
        return
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor.instrument_app(app, excluded_urls=PROBES, exclude_spans=QUIET_SPANS)


def in_memory_log_exporter() -> InMemoryLogRecordExporter:
    """Exportador de logs en memoria (tests). El SDK no tipa su constructor."""
    return InMemoryLogRecordExporter()  # type: ignore[no-untyped-call]


@dataclass(frozen=True, slots=True)
class RecordedTelemetry:
    telemetry: OTelTelemetry
    exporter: InMemorySpanExporter
    provider: TracerProvider
    metrics: InMemoryMetricReader
    logs: InMemoryLogRecordExporter

    def evaluation_events(self) -> list[ReadableLogRecord]:
        """Registros del canal de evaluación (12.P6), en orden de emisión."""
        return list(self.logs.get_finished_logs())

    def points(self, name: str) -> list[tuple[dict[str, Any], Any]]:
        """Puntos de una métrica: (atributos, valor). Valor = suma (contador), último valor
        (gauge) o el punto de histograma (`count`, `sum`, `bucket_counts`)."""
        data = self.metrics.get_metrics_data()
        found: list[tuple[dict[str, Any], Any]] = []
        for resource in data.resource_metrics if data else []:
            for scope in resource.scope_metrics:
                for metric in scope.metrics:
                    if metric.name != name:
                        continue
                    for point in metric.data.data_points:
                        value = getattr(point, "value", point)
                        found.append((dict(point.attributes or {}), value))
        return found

    def total(self, name: str, **attributes: Any) -> float:
        """Suma de un contador (o número de muestras de un histograma) con esos atributos."""
        total = 0.0
        for point_attributes, value in self.points(name):
            if all(point_attributes.get(k) == v for k, v in attributes.items()):
                total += getattr(value, "count", value)
        return total

    def spans(self) -> dict[str, ReadableSpan]:
        """Spans terminados por nombre (si se repite un nombre, el último)."""
        return {span.name: span for span in self.exporter.get_finished_spans()}

    def tree(self, *, attributes: Sequence[str] = ()) -> str:
        """Los spans como árbol de texto (padre → hijos por orden de inicio), una traza tras
        otra: lo que pintaría Jaeger, para tests y para el doc."""
        spans = sorted(self.exporter.get_finished_spans(), key=lambda s: s.start_time or 0)
        ids = {s.context.span_id for s in spans}
        children: dict[int | None, list[ReadableSpan]] = {}
        for span in spans:
            parent = span.parent.span_id if span.parent else None
            children.setdefault(parent if parent in ids else None, []).append(span)
        lines: list[str] = []

        def walk(span: ReadableSpan, depth: int) -> None:
            kind = span.kind.name.lower()
            values = span.attributes or {}
            extra = [key + "=" + str(values[key]) for key in attributes if key in values]
            error = " ERROR" if span.status.status_code is StatusCode.ERROR else ""
            trace_id = trace.format_trace_id(span.context.trace_id)[:8]
            line = f"{'  ' * depth}{span.name} [{kind}] trace={trace_id}{error}"
            lines.append(" ".join([line, *extra]))
            for child in children.get(span.context.span_id, []):
                walk(child, depth + 1)

        for root in children.get(None, []):
            walk(root, 0)
        return "\n".join(lines)


@contextmanager
def recording_telemetry(
    *, capture_content: bool = False, eval_agent: str = ""
) -> Iterator[RecordedTelemetry]:
    """Telemetría global que guarda spans, métricas y el canal de evaluación en memoria (tests y
    demos sin collector)."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    reader = InMemoryMetricReader()
    meters = MeterProvider(metric_readers=[reader])
    logs = in_memory_log_exporter()
    loggers = LoggerProvider()
    loggers.add_log_record_processor(SimpleLogRecordProcessor(logs))
    telemetry = OTelTelemetry(
        provider.get_tracer("test"),
        meter=meters.get_meter("test"),
        capture_content=capture_content,
        evaluation=loggers.get_logger(genai.EVALUATION_SCOPE),
        eval_agent=eval_agent,
    )
    previous = get_telemetry()
    set_telemetry(telemetry)
    try:
        yield RecordedTelemetry(telemetry, exporter, provider, reader, logs)
    finally:
        set_telemetry(previous)
        provider.shutdown()
        meters.shutdown()
        loggers.shutdown()


def shutdown_telemetry() -> None:
    """Vacía lo pendiente al parar el proceso (si no, se pierden los últimos spans y la última
    ventana de métricas)."""
    provider = trace.get_tracer_provider()
    if isinstance(provider, TracerProvider):
        provider.shutdown()
    meters = metrics.get_meter_provider()
    if isinstance(meters, MeterProvider):
        meters.shutdown()
    if _evaluation_provider is not None:
        _evaluation_provider.shutdown()
