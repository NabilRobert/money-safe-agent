"""Tracing's parts on their own: the stored trace context, failures without messages,
the provider request's metadata, and a model call's span. No database.

The whole payout's trace, end to end, is in `test_tracing_payout.py`.
"""

import json
from datetime import date

import anyio
import httpx2
import pytest
from openai import AsyncOpenAI
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import StatusCode

from app.agent.reader import OpenAIReader
from app.payouts.tables import Payout
from app.payouts.workflow import build_payout_request
from app.providers.webhooks import traceparent_of
from app.providers.xendit_schemas import PayoutWebhookEvent
from app.spend.prices import ModelPrice
from app.tracing import current_traceparent, span_under
from tests.tracing_support import SPANS

# A W3C traceparent as the spec writes its example.
STORED_TRACEPARENT = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
STORED_TRACE_ID = 0x4BF92F3577B34DA6A3CE929D0E0E4736
STORED_SPAN_ID = 0x00F067AA0BA902B7
# $0.05 and $0.40 per million tokens in and out: 2,000 and 150 tokens cost $0.00016.
TEST_PRICE = ModelPrice(
    input=0.05, cache_read=0.005, output=0.40, source="test", checked=date(2026, 12, 28)
)


def finished(name: str) -> ReadableSpan:
    """The latest finished span with this name."""
    return [span for span in SPANS.get_finished_spans() if span.name == name][-1]


def test_a_span_under_a_stored_traceparent_joins_that_trace() -> None:
    with span_under("test joins", STORED_TRACEPARENT):
        pass
    span = finished("test joins")
    assert span.context is not None
    assert span.context.trace_id == STORED_TRACE_ID
    assert span.parent is not None
    assert span.parent.span_id == STORED_SPAN_ID


def test_no_stored_traceparent_starts_a_new_trace() -> None:
    with span_under("test outer", STORED_TRACEPARENT), span_under("test new root", None):
        pass
    span = finished("test new root")
    assert span.parent is None
    assert span.context is not None
    assert span.context.trace_id != STORED_TRACE_ID


def test_a_malformed_traceparent_starts_a_new_trace_instead_of_failing() -> None:
    with span_under("test malformed", "00-not-a-trace-01"):
        pass
    assert finished("test malformed").parent is None


def test_with_no_span_recording_there_is_no_traceparent_to_store() -> None:
    with trace.use_span(trace.INVALID_SPAN):
        assert current_traceparent() is None


def test_the_current_traceparent_names_the_current_span() -> None:
    with span_under("test current", STORED_TRACEPARENT) as span:
        traceparent = current_traceparent()
    assert traceparent == f"00-{STORED_TRACE_ID:032x}-{span.get_span_context().span_id:016x}-01"


def test_a_failed_span_keeps_the_error_type_but_not_the_message() -> None:
    with pytest.raises(ValueError, match=r"supplier-letter\.pdf"):
        with span_under("test fails", None):
            raise ValueError("Can't read supplier-letter.pdf")
    span = finished("test fails")
    assert span.status.status_code == StatusCode.ERROR
    assert span.status.description is None
    assert (span.attributes or {})["error.type"] == "ValueError"
    assert not span.events  # No exception event, which would carry the message.


def payout_row() -> Payout:
    return Payout(
        supplier_name="PT Contoh",
        bank_bic="BMRIIDJA",
        account_number="1234567890",
        account_holder_name="PT Contoh",
        street_address="Jl. Contoh 1",
        city="Jakarta",
        amount=1_000_000,
        description="Invoice INV-1",
    )


def test_the_provider_request_carries_the_payouts_traceparent_in_its_metadata() -> None:
    request = build_payout_request(payout_row(), "ref-1", STORED_TRACEPARENT)
    sent = request.model_dump(mode="json", exclude_none=True)
    assert sent["metadata"] == {"traceparent": STORED_TRACEPARENT}


def test_a_request_with_no_trace_sends_no_metadata() -> None:
    request = build_payout_request(payout_row(), "ref-1", traceparent=None)
    assert "metadata" not in request.model_dump(mode="json", exclude_none=True)


def webhook_with_metadata(metadata: object) -> PayoutWebhookEvent:
    data = {
        "payout_id": "po-1",
        "reference_id": "ref-1",
        "status": "SUCCEEDED",
        "destination_currency": "IDR",
        "destination_amount": 1_000_000,
        "created": "2026-12-28T00:00:00Z",
        "updated": "2026-12-28T00:00:01Z",
        "metadata": metadata,
    }
    body = {"event": "v3_payout.succeeded", "business_id": "b-1", "created": "x", "data": data}
    return PayoutWebhookEvent.model_validate_json(json.dumps(body))


def test_a_webhook_gives_back_the_traceparent_its_payout_was_sent_with() -> None:
    event = webhook_with_metadata({"traceparent": STORED_TRACEPARENT})
    assert traceparent_of(event) == STORED_TRACEPARENT


def test_a_webhook_with_other_metadata_still_parses_and_has_no_trace() -> None:
    assert traceparent_of(webhook_with_metadata({"traceparent": 5, "tags": [1]})) is None
    assert traceparent_of(webhook_with_metadata(None)) is None


def completion_reply(request: httpx2.Request) -> httpx2.Response:  # noqa: ARG001 - any request.
    """An OpenAI-shaped answer: an empty credit note, 2,000 tokens in and 150 out."""
    reading = {"number": None, "invoice_number": None, "amount": None}
    return httpx2.Response(
        200,
        json={
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 0,
            "model": "gpt-5-nano",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": json.dumps(reading)},
                }
            ],
            "usage": {"prompt_tokens": 2_000, "completion_tokens": 150, "total_tokens": 2_150},
        },
    )


def test_a_model_call_span_has_its_tokens_and_cost_but_not_the_document() -> None:
    http_client = httpx2.AsyncClient(transport=httpx2.MockTransport(completion_reply))
    model = AsyncOpenAI(
        api_key="test-not-a-key", base_url="http://model.test/v1", http_client=http_client
    )
    reader = OpenAIReader(model, "gpt-5-nano", TEST_PRICE)
    anyio.run(reader.read, "credit_note", "Nota kredit PT Contoh untuk rekening 1234567890")
    attributes = dict(finished("chat gpt-5-nano").attributes or {})
    assert attributes["gen_ai.operation.name"] == "chat"
    assert attributes["gen_ai.request.model"] == "gpt-5-nano"
    assert attributes["gen_ai.usage.input_tokens"] == 2_000
    assert attributes["gen_ai.usage.output_tokens"] == 150
    assert attributes["agentobs.cost.usd"] == pytest.approx(0.00016)
    text_values = [value for value in attributes.values() if isinstance(value, str)]
    assert not [value for value in text_values if "PT Contoh" in value or "1234" in value]
