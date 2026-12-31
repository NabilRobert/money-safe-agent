"""The agent's tools server, called in-process with the MCP SDK's own client.

What the tools can't do matters as much as what they do: no tool takes or returns a bank
account, a drafted pack is closed, and code's own readings can't be replaced.
These render documents (WeasyPrint's Pango) and need the test database.
"""

import json
import re
from collections.abc import Mapping
from pathlib import Path
from uuid import UUID

import anyio
import httpx
import pytest
from mcp import Client
from mcp.types import CallToolResult, TextContent
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_sessionmaker
from app.packs.drafting import draft_pack
from app.packs.tables import Document
from app.payouts.tables import Payout
from app.reading.ladder import read_document
from app.tools.http import create_tools_app
from app.tools.lookups import DeliveryNoteView, PurchaseOrderView, SupplierView
from app.tools.server import TOOL_NAMES, build_server
from docgen.keys import Pack as AnswerKey
from tests.agent_support import stored_pack
from tests.answer_keys import faktur_fields, invoice_details
from tests.servers import serve_in_thread

TEST_TOOLS_KEY = "test-tools-key-not-a-secret"


async def call(name: str, arguments: Mapping[str, object]) -> CallToolResult:
    async with Client(build_server(get_sessionmaker())) as client:
        return await client.call_tool(name, dict(arguments))


def call_tool(name: str, arguments: Mapping[str, object]) -> CallToolResult:
    return anyio.run(call, name, arguments)


def text_of(result: CallToolResult) -> str:
    return "\n".join(item.text for item in result.content if isinstance(item, TextContent))


def schemas_of_every_tool() -> list[dict[str, object]]:
    async def listed() -> list[dict[str, object]]:
        async with Client(build_server(get_sessionmaker())) as client:
            tools = (await client.list_tools()).tools
        return [tool.input_schema for tool in tools] + [
            tool.output_schema for tool in tools if tool.output_schema is not None
        ]

    return anyio.run(listed)


def keys_in(schema: dict[str, object]) -> set[str]:
    """Every key anywhere in a JSON schema: property names and $defs names."""
    return set(re.findall(r'"([^"]+)"\s*:', json.dumps(schema)))


def document_id(session: Session, pack_id: UUID, kind: str) -> UUID:
    query = select(Document.id).where(Document.pack_id == pack_id, Document.kind == kind)
    return session.scalars(query).one()


def readings_of(key: AnswerKey) -> dict[str, dict[str, object]]:
    faktur = faktur_fields(key)
    readings = {"invoice": invoice_details(key).model_dump(mode="json")}
    if faktur is not None:
        readings["faktur"] = faktur.model_dump(mode="json")
    return readings


def test_the_server_offers_exactly_the_six_tools(database_url: str) -> None:  # noqa: ARG001
    async def names() -> list[str]:
        async with Client(build_server(get_sessionmaker())) as client:
            return [tool.name for tool in (await client.list_tools()).tools]

    assert sorted(anyio.run(names)) == sorted(TOOL_NAMES)


def test_no_tool_takes_or_returns_a_bank_account(database_url: str) -> None:  # noqa: ARG001
    names: set[str] = set()
    for schema in schemas_of_every_tool():
        names |= keys_in(schema)
    assert not [name for name in names if "account" in name.lower()]


def test_an_account_slipped_into_the_invoice_reading_is_refused(
    session: Session, tmp_path: Path
) -> None:
    key, pack = stored_pack(session, 1, 1, tmp_path)
    readings = readings_of(key)
    readings["invoice"] = readings["invoice"] | {"pay_to": {"account_number": "9999999999"}}
    result = call_tool("draft_payout", {"pack_id": str(pack.id), **readings})
    assert result.is_error
    assert session.scalars(select(Payout).where(Payout.pack_id == pack.id)).first() is None


def test_an_account_passed_beside_the_readings_goes_nowhere(
    session: Session, tmp_path: Path
) -> None:
    key, pack = stored_pack(session, 1, 2, tmp_path)
    extra: dict[str, object] = {"pack_id": str(pack.id), "account_number": "9999999999"}
    arguments = extra | readings_of(key)
    result = call_tool("draft_payout", arguments)
    assert not result.is_error, text_of(result)
    payout = session.scalars(select(Payout).where(Payout.pack_id == pack.id)).one()
    assert payout.account_number == key.account_on_file.account_number
    assert payout.amount == key.expected.payout


def test_read_document_gives_the_text_of_a_waiting_pack(session: Session, tmp_path: Path) -> None:
    key, pack = stored_pack(session, 1, 3, tmp_path)
    invoice_id = document_id(session, pack.id, "invoice")
    arguments: dict[str, object] = {"pack_id": str(pack.id), "document_id": str(invoice_id)}
    result = call_tool("read_document", arguments)
    assert key.invoice.number in text_of(result)


def test_read_document_refuses_a_document_of_another_pack(session: Session, tmp_path: Path) -> None:
    _, mine = stored_pack(session, 1, 91, tmp_path / "mine")
    other_key, other = stored_pack(session, 1, 92, tmp_path / "other")
    other_invoice = document_id(session, other.id, "invoice")
    arguments: dict[str, object] = {"pack_id": str(mine.id), "document_id": str(other_invoice)}
    result = call_tool("read_document", arguments)
    assert result.is_error
    assert "has no document" in text_of(result)
    assert other_key.invoice.number not in text_of(result)


def test_read_document_refuses_a_drafted_pack(session: Session, tmp_path: Path) -> None:
    _, pack = stored_pack(session, 1, 4, tmp_path)
    draft_pack(session, pack.id)
    session.commit()
    invoice_id = document_id(session, pack.id, "invoice")
    arguments: dict[str, object] = {"pack_id": str(pack.id), "document_id": str(invoice_id)}
    result = call_tool("read_document", arguments)
    assert result.is_error
    assert "no longer waiting" in text_of(result)


def test_draft_payout_does_not_replace_a_reading_code_made(
    session: Session, tmp_path: Path
) -> None:
    key, pack = stored_pack(session, 1, 5, tmp_path)
    read_document(session, session.get_one(Document, document_id(session, pack.id, "invoice")))
    session.commit()
    result = call_tool("draft_payout", {"pack_id": str(pack.id), **readings_of(key)})
    assert result.is_error
    assert "Code already read" in text_of(result)


def test_a_supplier_is_found_by_npwp_without_its_bank_details(
    session: Session, tmp_path: Path
) -> None:
    key, _ = stored_pack(session, 1, 6, tmp_path)
    assert key.supplier.npwp is not None
    result = call_tool("get_supplier", {"npwp": key.supplier.npwp})
    assert SupplierView.model_validate_json(text_of(result)).name == key.supplier.name
    assert key.account_on_file.account_number not in text_of(result)


def test_a_purchase_order_and_its_receipt_are_found_by_number(
    session: Session, tmp_path: Path
) -> None:
    key, _ = stored_pack(session, 1, 7, tmp_path)
    order = call_tool("find_purchase_order", {"number": key.purchase_order.number.lower()})
    receipt = call_tool("find_delivery_note", {"number": key.delivery.number})
    found_order = PurchaseOrderView.model_validate_json(text_of(order))
    found_receipt = DeliveryNoteView.model_validate_json(text_of(receipt))
    assert len(found_order.lines) == len(key.purchase_order.lines)
    assert found_receipt.purchase_order_number == key.purchase_order.number


def test_paid_invoices_are_listed_for_the_supplier(session: Session, tmp_path: Path) -> None:
    key, _ = stored_pack(session, 1, 8, tmp_path)
    supplier = call_tool("get_supplier", {"npwp": key.supplier.npwp})
    supplier_id = SupplierView.model_validate_json(text_of(supplier)).id
    listed = call_tool("list_paid_invoices", {"supplier_id": str(supplier_id)})
    numbers = text_of(listed)
    assert all(paid.number in numbers for paid in key.history)


def test_a_call_without_the_gateways_key_is_refused(database_url: str) -> None:  # noqa: ARG001
    app = create_tools_app(get_sessionmaker(), TEST_TOOLS_KEY, ["127.0.0.1:*"])
    with serve_in_thread(app) as url:
        refused = httpx.post(f"{url}/mcp", json={}, timeout=5)
        wrong = httpx.post(f"{url}/mcp", json={}, headers={"Authorization": "Bearer nope"})
        health = httpx.get(f"{url}/healthz", timeout=5)
    assert refused.status_code == 401
    assert wrong.status_code == 401
    assert health.status_code == 200


def test_the_tools_server_does_not_start_without_a_key(database_url: str) -> None:  # noqa: ARG001
    with pytest.raises(ValueError, match="TOOLS_KEY is not set"):
        create_tools_app(get_sessionmaker(), "", ["127.0.0.1:*"])
