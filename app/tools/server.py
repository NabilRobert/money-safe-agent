"""The agent's six tools as an MCP server (D10), reached only through mcp-security-gateway.

The gateway checks the agent's key, allows only these tools (deny by default), scans every
output for injected instructions and writes the audit log (`ops/gateway/`). This server
is the narrow end: no free-form queries, no bank accounts out, no account field in, and
no approve tool. The descriptions are read by the model, and scanned by the gateway like
any output, so they stay plain statements of what each tool does.

Each tool runs its database work on a worker thread: OCR can take seconds and must not
hold up other sessions. A refused call comes back as a tool error with the refusal's text.
"""

from collections.abc import Callable
from functools import partial
from uuid import UUID

import anyio.to_thread
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy.orm import Session, sessionmaker

from app.reading.fields import CreditNoteFields, FakturFields, InvoiceDetails
from app.refusal import Refusal
from app.tools.drafting import AgentReadings, DraftView, draft_from_readings
from app.tools.lookups import (
    DeliveryNoteView,
    PaidInvoiceView,
    PurchaseOrderView,
    SupplierView,
    delivery_note_by_number,
    paid_invoices_of,
    purchase_order_by_number,
    supplier_by_npwp,
    text_of_document,
)

SERVER_NAME = "money-safe-ap-tools"
TOOL_NAMES = (
    "read_document",
    "get_supplier",
    "find_purchase_order",
    "find_delivery_note",
    "list_paid_invoices",
    "draft_payout",
)


class InSession:
    """Runs one tool's database work in a session of its own, on a worker thread."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions

    async def __call__[Result](
        self, work: Callable[[Session], Result], *, commit: bool = False
    ) -> Result:
        def in_a_session() -> Result:
            with self.sessions() as session:
                result = work(session)
                if commit:
                    session.commit()
                return result

        try:
            return await anyio.to_thread.run_sync(in_a_session)
        except Refusal as refusal:
            raise ToolError(refusal.detail) from refusal


def build_server(sessions: sessionmaker[Session]) -> MCPServer:
    """The MCP server with the six tools, each run in a session made by `sessions`."""
    server = MCPServer(name=SERVER_NAME)
    run = InSession(sessions)
    add_lookups(server, run)
    add_draft_payout(server, run)
    return server


def add_lookups(server: MCPServer, run: InSession) -> None:
    @server.tool()
    async def read_document(pack_id: UUID, document_id: UUID) -> str:
        """The text of one document in a pack waiting to be drafted, as code extracted it."""
        work = partial(text_of_document, pack_id=pack_id, document_id=document_id)
        return await run(work)

    @server.tool()
    async def get_supplier(npwp: str) -> SupplierView | None:
        """The supplier on record with this NPWP, or null if there is none."""
        return await run(partial(supplier_by_npwp, npwp=npwp))

    @server.tool()
    async def find_purchase_order(number: str) -> PurchaseOrderView | None:
        """The buyer's purchase order with this number and its lines, or null."""
        return await run(partial(purchase_order_by_number, number=number))

    @server.tool()
    async def find_delivery_note(number: str) -> DeliveryNoteView | None:
        """What the buyer recorded as received under this delivery note number, or null."""
        return await run(partial(delivery_note_by_number, number=number))

    @server.tool()
    async def list_paid_invoices(supplier_id: UUID) -> list[PaidInvoiceView]:
        """Invoices already paid to this supplier, oldest first."""
        return await run(partial(paid_invoices_of, supplier_id=supplier_id))


def add_draft_payout(server: MCPServer, run: InSession) -> None:
    @server.tool()
    async def draft_payout(
        pack_id: UUID,
        invoice: InvoiceDetails | None = None,
        faktur: FakturFields | None = None,
        credit_note: CreditNoteFields | None = None,
    ) -> DraftView:
        """Hand in readings of the pack's documents that code couldn't read; code then
        checks them and drafts the payout. Pass only the kinds you were asked to read."""
        readings = AgentReadings(invoice=invoice, faktur=faktur, credit_note=credit_note)
        work = partial(draft_from_readings, pack_id=pack_id, readings=readings)
        return await run(work, commit=True)
