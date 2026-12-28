"""Spans the tests can read: one in-memory exporter for the whole test run.

Installed when conftest imports this module, before any test starts DBOS, so tracing is
on in every test, as in a deployment with an endpoint set. A tracer provider can only be
set once per process, which is why there is one exporter, not one per test.
"""

import time

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.tracing import install_tracing

SPANS = InMemorySpanExporter()
install_tracing("money-safe-test", endpoint="", exporter=SPANS)

SPAN_WAIT_SECONDS = 10.0


def spans_in_trace(trace_id: int) -> list[ReadableSpan]:
    """Every finished span of one trace. Other tests' late workflows add spans of their
    own traces at any time, so tests look at one trace, never at the whole list."""
    return [
        span
        for span in SPANS.get_finished_spans()
        if span.context is not None and span.context.trace_id == trace_id
    ]


def names_in_trace(trace_id: int) -> set[str]:
    return {span.name for span in spans_in_trace(trace_id)}


def wait_for_spans(trace_id: int, names: set[str]) -> set[str]:
    """The trace's span names once all of `names` are among them, or when time is up."""
    deadline = time.monotonic() + SPAN_WAIT_SECONDS
    found = names_in_trace(trace_id)
    while not names <= found and time.monotonic() < deadline:
        time.sleep(0.1)
        found = names_in_trace(trace_id)
    return found
