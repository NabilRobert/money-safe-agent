"""Tracing: one OpenTelemetry trace per payout (D13), after agent-observability's
conventions (its docs/conventions.md).

A payout's work is spread over three processes and can take days, so it is joined into
one trace by storing the trace context, not by keeping a span open:
- Taking a pack in starts the trace. Its W3C `traceparent` is stored on the pack
  (`packs.trace_context`); a payout's trace is its pack's.
- Later work on the pack or its payout (drafting, the agent, an approval, a webhook)
  starts its span under that stored context (`span_under`).
- The payout workflow is queued with the context, and DBOS makes the workflow's and its
  steps' spans itself, even after a restart.
- The provider request carries the same `traceparent` in the payout's `metadata`, and
  the webhook reads it back from there.

With no endpoint set (OTEL_EXPORTER_OTLP_TRACES_ENDPOINT), no tracer provider is
installed: every span is a no-op and no trace context is stored. Spans hold ids,
statuses, counts, flag codes, models, tokens and costs; never names, account numbers,
amounts, document text or model output (the conventions' rule 5, with content capture
always off).
"""

import os
from collections.abc import Generator
from contextlib import contextmanager
from typing import Final

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter
from opentelemetry.trace import Span, SpanKind, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from opentelemetry.util.types import Attributes

# One service per process, as the trace viewer lists them.
API_SERVICE: Final = "money-safe-api"
WORKER_SERVICE: Final = "money-safe-worker"
TOOLS_SERVICE: Final = "money-safe-tools"
TRACER_NAME: Final = "money-safe-agent"
TRACEPARENT: Final = "traceparent"
ERROR_TYPE: Final = "error.type"
SEMCONV_OPT_IN: Final = "OTEL_SEMCONV_STABILITY_OPT_IN"
# This project's own attributes (the conventions' rule 6).
PACK_ID: Final = "money_safe.pack.id"
PAYOUT_ID: Final = "money_safe.payout.id"

# Only the W3C trace context, never baggage, which could carry anything into the provider.
_propagator = TraceContextTextMapPropagator()


def install_tracing(service_name: str, endpoint: str, exporter: SpanExporter | None = None) -> None:
    """Send this process's spans to `exporter` (tests) or to the OTLP `endpoint`; with
    neither, install nothing, so tracing stays off.

    The batch processor sends spans every few seconds; a worker stopped with SIGTERM can
    lose the last few. The payout itself is unaffected: DBOS resumes it on the next start.
    """
    if exporter is None and not endpoint:
        return
    # The current HTTP attribute names (http.request.method, url.full) on the provider
    # client's spans, not the old ones. Read once, when the first client is instrumented.
    os.environ.setdefault(SEMCONV_OPT_IN, "http")
    if exporter is None:
        processor: BatchSpanProcessor | SimpleSpanProcessor = BatchSpanProcessor(
            OTLPSpanExporter(endpoint=endpoint)
        )
    else:
        processor = SimpleSpanProcessor(exporter)
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    provider.add_span_processor(processor)
    trace.set_tracer_provider(provider)


def is_tracing_on() -> bool:
    """True once `install_tracing` has installed a real provider in this process."""
    return isinstance(trace.get_tracer_provider(), TracerProvider)


def current_traceparent() -> str | None:
    """The current span's `traceparent`; None when there is no current span, or tracing
    is off, so its spans don't record."""
    carrier: dict[str, str] = {}
    _propagator.inject(carrier)
    return carrier.get(TRACEPARENT)


def context_from(traceparent: str | None) -> Context:
    """The context to start a span under: the stored trace, or a new trace when there is
    none (tracing was off when the pack came in, or a hand-entered payout with no pack).
    A malformed value also starts a new trace; it never raises."""
    if traceparent is None:
        return Context()
    return _propagator.extract({TRACEPARENT: traceparent})


@contextmanager
def span_under(
    name: str,
    traceparent: str | None,
    kind: SpanKind = SpanKind.INTERNAL,
    attributes: Attributes = None,
) -> Generator[Span]:
    """A span in the stored trace `traceparent`, made the current span while it runs."""
    with _started_span(name, context_from(traceparent), kind, attributes) as span:
        yield span


@contextmanager
def child_span(
    name: str, kind: SpanKind = SpanKind.INTERNAL, attributes: Attributes = None
) -> Generator[Span]:
    """A span under the current one, made the current span while it runs."""
    with _started_span(name, None, kind, attributes) as span:
        yield span


@contextmanager
def _started_span(
    name: str, context: Context | None, kind: SpanKind, attributes: Attributes
) -> Generator[Span]:
    """A failure marks the span ERROR with `error.type`, the exception's class. The SDK's
    own recording is off: it copies the exception's message, which can quote a file
    name or a reason, into the span (the conventions' rules 3 and 5)."""
    with trace.get_tracer(TRACER_NAME).start_as_current_span(
        name,
        context=context,
        kind=kind,
        attributes=attributes,
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        try:
            yield span
        except Exception as error:
            mark_failed(span, type(error).__name__)
            raise


def mark_failed(span: Span, error_type: str) -> None:
    """Mark the span ERROR with a short, stable `error.type`, and no message."""
    span.set_status(StatusCode.ERROR)
    span.set_attribute(ERROR_TYPE, error_type)
