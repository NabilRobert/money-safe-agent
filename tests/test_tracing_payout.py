"""One trace per payout (05, "Tracing"): from the pack to the ledger and the webhook, the
agent's calls included, and nothing in it that is content.

Renders documents (WeasyPrint's Pango) and needs the test database and DBOS; the gateway
test also starts the gateway (gateway_support).
"""

import json
from pathlib import Path

import anyio
import pytest
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from sqlalchemy.orm import Session

from app.agent.runner import AgentRun, run_agent
from app.agent.tools_client import ApTools, gateway_client
from app.api.main import api
from app.db import get_sessionmaker
from app.packs.tables import Pack
from app.payouts.tables import Payout
from app.tracing import span_under
from tests.agent_support import TEST_SPENDING, ScriptedReader, stored_pack
from tests.conftest import TEST_CALLBACK_TOKEN
from tests.gateway_support import running_gateway
from tests.support import signed_in_client
from tests.test_agent import run_in_process
from tests.test_end_to_end import CLEAN_CASE, rendered_pack, submit, wait_until_paid
from tests.tracing_support import SPANS, spans_in_trace, wait_for_spans

pytestmark = pytest.mark.usefixtures("dbos_launched")

# A paid payout's trace, in the order the work happens.
PAYOUT_SPANS = {
    "receive pack",
    "draft pack",
    "run checks",
    "approve payout",
    "pay_payout",  # DBOS's span for the workflow, and its steps below.
    "submit_attempt_step",
    "POST",  # The provider request.
    "check_attempt_step",
    "post ledger entry",
    "receive webhook",
    "apply_provider_event",
}
AGENT_SPANS = {
    "invoke_agent payout drafter",
    "execute_tool read_document",
    "execute_tool draft_payout",
    "run checks",  # Inside the tools server's draft_payout.
}


def trace_id_of(traceparent: str | None) -> int:
    assert traceparent is not None, "the pack was taken in with tracing on"
    context = TraceContextTextMapPropagator().extract({"traceparent": traceparent})
    return trace.get_current_span(context).get_span_context().trace_id


def text_and_numbers_in(trace_id: int) -> tuple[list[str], list[object]]:
    """Every attribute value in the trace, list items included: the strings, and the rest."""
    texts: list[str] = []
    others: list[object] = []
    for span in spans_in_trace(trace_id):
        for value in (span.attributes or {}).values():
            items = list(value) if isinstance(value, tuple | list) else [value]
            for item in items:
                if isinstance(item, str):
                    texts.append(item)
                else:
                    others.append(item)
    return texts, others


def test_a_paid_payout_is_one_trace_from_its_pack_to_the_ledger_and_the_webhook(
    session: Session, tmp_path: Path
) -> None:
    rendered_pack(session, CLEAN_CASE, 31, tmp_path)
    sari = signed_in_client(session, "trace-sari", "ap_staff")
    budi = signed_in_client(session, "trace-budi", "approver")
    pack = submit(sari, tmp_path)
    payout = sari.get(f"/v1/payouts/{pack['payout_id']}").json()
    approval = {"draft_version": payout["draft_version"]}
    assert budi.post(f"/v1/payouts/{payout['id']}/approvals", json=approval).status_code == 201
    assert wait_until_paid(budi, payout["id"]) == "succeeded"
    trace_id = trace_id_of(session.get_one(Pack, pack["id"]).trace_context)
    assert wait_for_spans(trace_id, PAYOUT_SPANS) >= PAYOUT_SPANS
    roots = [span for span in spans_in_trace(trace_id) if span.parent is None]
    assert [span.name for span in roots] == ["receive pack"]


def test_a_payouts_trace_holds_no_names_accounts_or_amounts(
    session: Session, tmp_path: Path
) -> None:
    rendered_pack(session, CLEAN_CASE, 32, tmp_path)
    sari = signed_in_client(session, "trace-sari", "ap_staff")
    budi = signed_in_client(session, "trace-budi", "approver")
    pack = submit(sari, tmp_path)
    payout = sari.get(f"/v1/payouts/{pack['payout_id']}").json()
    approval = {"draft_version": payout["draft_version"]}
    budi.post(f"/v1/payouts/{payout['id']}/approvals", json=approval)
    assert wait_until_paid(budi, payout["id"]) == "succeeded"
    trace_id = trace_id_of(session.get_one(Pack, pack["id"]).trace_context)
    wait_for_spans(trace_id, PAYOUT_SPANS)
    row = session.get_one(Payout, payout["id"])
    texts, others = text_and_numbers_in(trace_id)
    content = [row.supplier_name, row.account_number, row.account_holder_name, row.city]
    assert not [value for value in texts for item in content if item in value]
    assert row.amount not in others


def test_the_agents_run_is_one_span_holding_its_tool_calls(
    session: Session, tmp_path: Path
) -> None:
    key, pack = stored_pack(session, 1, 41, tmp_path)
    with span_under("test pack", None) as root:
        run_in_process(pack.id, ScriptedReader(key))
    names = {span.name for span in spans_in_trace(root.get_span_context().trace_id)}
    assert names >= AGENT_SPANS
    # The MCP SDK's own client and server spans, with the context it carried in `_meta`.
    assert "tools/call read_document" in names


def test_the_trace_crosses_the_gateway_to_the_tools_server(
    session: Session, tmp_path: Path
) -> None:
    key, pack = stored_pack(session, 1, 42, tmp_path / "pack")

    async def run() -> AgentRun:
        async with gateway_client(gateway.url, gateway.key) as client:
            return await run_agent(
                get_sessionmaker(), pack.id, ApTools(client), ScriptedReader(key), TEST_SPENDING
            )

    with running_gateway(tmp_path) as gateway, span_under("test pack", None) as root:
        anyio.run(run)
    names = {span.name for span in spans_in_trace(root.get_span_context().trace_id)}
    assert {"tools/call read_document", "tools/call draft_payout"} <= names


def test_a_webhook_for_a_payout_sent_without_a_trace_starts_its_own() -> None:
    event = {
        "event": "v3_payout.succeeded",
        "business_id": "b-1",
        "created": "2026-12-28T00:00:00Z",
        "data": {
            "payout_id": "po-trace-untraced",
            "reference_id": "not-ours-trace-1",
            "status": "SUCCEEDED",
            "destination_currency": "IDR",
            "destination_amount": 1_000,
            "created": "2026-12-28T00:00:00Z",
            "updated": "2026-12-28T00:00:01Z",
        },
    }
    response = TestClient(api).post(
        "/webhooks/xendit/payouts",
        content=json.dumps(event),
        headers={"x-callback-token": TEST_CALLBACK_TOKEN},
    )
    assert response.status_code == 200
    spans = [
        span
        for span in SPANS.get_finished_spans()
        if (span.attributes or {}).get("money_safe.provider.payout_id") == "po-trace-untraced"
    ]
    assert [span.parent for span in spans] == [None]
