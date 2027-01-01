"""Logs, spans and metrics, the same way for every service."""

import asyncio
import json
import logging
import sys
import time
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import SpanKind, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, ProcessCollector
from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger("shop.http")
propagator = TraceContextTextMapPropagator()
_STANDARD_FIELDS = set(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}


@dataclass
class Capture:
    """Collects telemetry in memory instead of sending it away."""

    logs: list[dict] = field(default_factory=list)
    spans: list[dict] = field(default_factory=list)


@dataclass
class _Request:
    telemetry: "Telemetry"
    scope: Scope
    db_queries: int = 0

    @property
    def route(self) -> str:
        matched = self.scope.get("route")
        return f"{self.scope['method']} {matched.path if matched else '(no route)'}"


_request: ContextVar[_Request | None] = ContextVar("request", default=None)


class Telemetry:
    def __init__(self, service: str, otlp_endpoint: str | None = None, capture: Capture | None = None) -> None:
        self.service = service
        resource = Resource.create({"service.name": service})
        self.tracing = TracerProvider(resource=resource)
        self.tracer = self.tracing.get_tracer("shop")
        self._shutdown: list[Callable[[], None]] = [self.tracing.shutdown]
        if capture:
            self.tracing.add_span_processor(SimpleSpanProcessor(_ListExporter(service, capture.spans)))
            _handle_logs_with(service, capture.logs.append)
        elif otlp_endpoint:
            self.tracing.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(f"{otlp_endpoint}/v1/traces")))
            logs = LoggerProvider(resource=resource)
            logs.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter(f"{otlp_endpoint}/v1/logs")))
            self._shutdown.append(logs.shutdown)
            otlp_log = logs.get_logger("shop")

            def write(record: dict) -> None:
                _print(record)
                otlp_log.emit(severity_text=record["level"], body=json.dumps(record, default=str))

            _handle_logs_with(service, write)
        else:
            _handle_logs_with(service, _print)

        self.registry = CollectorRegistry()
        ProcessCollector(registry=self.registry)
        self.requests = Counter("http_requests", "Requests", ["route", "status"], registry=self.registry)
        self.latency = Histogram("http_request_duration_seconds", "Latency", ["route"], registry=self.registry)
        self.queries = Counter("db_queries", "Database queries", ["route"], registry=self.registry)
        self._gauges: dict[str, Gauge] = {}

    def set_gauge(self, name: str, value: float) -> None:
        if name not in self._gauges:
            self._gauges[name] = Gauge(name, name.replace("_", " "), registry=self.registry)
        self._gauges[name].set(value)

    def shutdown(self) -> None:
        for stop in self._shutdown:
            stop()


@contextmanager
def span(name: str, **attributes) -> Iterator[trace.Span]:
    """A child span of the current request. Does nothing outside of one."""
    request = _request.get()
    if request is None:
        yield trace.INVALID_SPAN
        return
    attributes["http.route"] = request.route
    with request.telemetry.tracer.start_as_current_span(name, kind=SpanKind.CLIENT, attributes=attributes) as current:
        yield current


def count_query() -> None:
    request = _request.get()
    if request is not None:
        request.db_queries += 1


class TelemetryMiddleware:
    def __init__(self, app: ASGIApp, telemetry: Telemetry) -> None:
        self.app = app
        self.telemetry = telemetry

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = _Request(self.telemetry, scope)
        token = _request.set(request)
        status = 500
        started = False
        begin = time.perf_counter()

        async def watch(message: Message) -> None:
            nonlocal status, started
            if message["type"] == "http.response.start":
                status, started = message["status"], True
            await send(message)

        carrier = {key.decode("latin-1"): value.decode("latin-1") for key, value in scope["headers"]}
        parent = propagator.extract(carrier)
        try:
            with self.telemetry.tracer.start_as_current_span(
                scope["path"], context=parent, kind=SpanKind.SERVER
            ) as current:
                try:
                    await self.app(scope, receive, watch)
                except asyncio.CancelledError:
                    status = 499
                    raise
                except Exception:
                    log.exception("unhandled_error")
                    if not started:
                        await _internal_error(watch)
                finally:
                    self._record(request, current, status, time.perf_counter() - begin)
        finally:
            _request.reset(token)

    def _record(self, request: _Request, current: trace.Span, status: int, seconds: float) -> None:
        route = request.route
        current.update_name(route)
        current.set_attributes(
            {"http.route": route, "http.status_code": status, "db_queries": request.db_queries}
        )
        if status >= 500:
            current.set_status(Status(StatusCode.ERROR))
        self.telemetry.requests.labels(route, str(status)).inc()
        self.telemetry.latency.labels(route).observe(seconds)
        self.telemetry.queries.labels(route).inc(request.db_queries)
        level = logging.WARNING if status >= 500 else logging.INFO
        log.log(level, "request", extra={"status": status, "duration_ms": round(seconds * 1000, 2)})


async def _internal_error(send: Send) -> None:
    trace_id = f"{trace.get_current_span().get_span_context().trace_id:032x}"
    body = json.dumps({"detail": "internal error", "trace_id": trace_id}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    await send({"type": "http.response.start", "status": 500, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class _ListExporter(SpanExporter):
    def __init__(self, service: str, target: list[dict]) -> None:
        self._service = service
        self._target = target

    def export(self, spans) -> SpanExportResult:
        self._target.extend(_span_record(self._service, item) for item in spans)
        return SpanExportResult.SUCCESS


def _span_record(service: str, item: ReadableSpan) -> dict:
    attributes = dict(item.attributes or {})
    return {
        "trace_id": f"{item.context.trace_id:032x}",
        "span_id": f"{item.context.span_id:016x}",
        "parent_id": f"{item.parent.span_id:016x}" if item.parent else None,
        "service": service,
        "name": item.name,
        "route": attributes.pop("http.route", None),
        # The HTTP status of a request; of any other span 500 if it failed.
        "status": attributes.get("http.status_code", 500 if item.status.status_code is StatusCode.ERROR else None),
        "duration_ms": round((item.end_time - item.start_time) / 1e6, 3),
        "attrs": attributes,
    }


class _JsonHandler(logging.Handler):
    def __init__(self, service: str, write: Callable[[dict], None]) -> None:
        super().__init__()
        self._service = service
        self._write = write

    def emit(self, record: logging.LogRecord) -> None:
        request = _request.get()
        # Several services share one process in the tests: each handler keeps to the requests of its own.
        if request is not None and request.telemetry.service != self._service:
            return
        context = trace.get_current_span().get_span_context()
        entry = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "service": self._service,
            "msg": record.getMessage(),
            "trace_id": f"{context.trace_id:032x}" if context.is_valid else None,
            "route": request.route if request else None,
        }
        entry |= {key: value for key, value in vars(record).items() if key not in _STANDARD_FIELDS}
        if record.exc_info and record.exc_info[1]:
            error = record.exc_info[1]
            entry |= {
                "exc_type": type(error).__name__,
                "exc": str(error),
                "stack": "".join(traceback.format_exception(error)),
            }
        self._write(entry)


def _print(record: dict) -> None:
    sys.stdout.write(json.dumps(record, default=str) + "\n")
    sys.stdout.flush()


def _handle_logs_with(service: str, write: Callable[[dict], None]) -> None:
    root = logging.getLogger("shop")
    root.setLevel(logging.INFO)
    root.propagate = False
    root.handlers = [handler for handler in root.handlers if getattr(handler, "_service", service) != service]
    root.addHandler(_JsonHandler(service, write))
