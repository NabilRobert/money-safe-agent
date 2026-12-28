"""Running the agent on one pack: code picks what to read, the graph reads it, code records.

The pack's documents with no stored reading are the agent's (`unread_documents`): after
the ladder, those are the ones code couldn't read. Before the ladder (a pack still
`received`), that is every document, which is how the eval forces the model to read a
whole pack (D21). Account letters stay with code, which reads them even here.

Every model call is counted on the pack, the headline being how many packs need none (D21),
and priced into the spend table for the cost cap (D14). Before the first call, today's
share of the budget is checked; once it is used, the run doesn't start. A run that stops
early, or can't run at all, leaves the pack in `needs_agent` with the reason: it fails
towards a person, never towards a payout.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final
from uuid import UUID

import anyio.to_thread
from openai import AsyncOpenAI
from sqlalchemy.orm import Session, sessionmaker

from app.agent.graph import DocumentToRead, first_state, run_graph
from app.agent.reader import FieldReader, OpenAIReader
from app.agent.tools_client import ApTools, gateway_client
from app.db import get_sessionmaker
from app.packs.drafting import set_status, unread_documents
from app.packs.tables import Pack
from app.reading.fields import AgentKind
from app.settings import Settings, get_settings
from app.spend.budget import SPENDING_CAP_REASON, TokenUsage, budget_today, record_calls
from app.spend.prices import ModelPrice, price_for
from app.tools.drafting import DraftView
from app.tracing import child_span

logger = logging.getLogger(__name__)

# The agent as its trace span names it (gen_ai.agent.name).
AGENT_NAME: Final = "payout drafter"

# The stored kind as its Literal, for the kinds the agent reads.
AGENT_KINDS: Final[dict[str, AgentKind]] = {
    "invoice": "invoice",
    "faktur": "faktur",
    "credit_note": "credit_note",
}


@dataclass(frozen=True)
class AgentRun:
    """How one agent run on a pack ended."""

    drafted: DraftView | None  # None when the run stopped before a draft.
    stopped: str | None  # Why it stopped early; None when it drafted.
    calls: list[TokenUsage]  # One per model call made.


@dataclass(frozen=True)
class Spending:
    """How the run's calls are priced, and the budget they come out of (D14)."""

    price_id: str
    price: ModelPrice
    monthly_budget_usd: float


def spending_from(settings: Settings) -> Spending:
    """The configured model's price and budget. Raises UnknownModelPriceError when the
    model has no price, since then nothing could be counted."""
    return Spending(
        price_id=settings.model_price_id,
        price=price_for(settings.model_price_id),
        monthly_budget_usd=settings.model_monthly_budget_usd,
    )


def documents_to_read(session: Session, pack_id: UUID) -> list[DocumentToRead]:
    """The pack's unread documents of the kinds the agent reads."""
    return [
        DocumentToRead(
            document_id=document.id, kind=AGENT_KINDS[document.kind], filename=document.filename
        )
        for document in unread_documents(session, pack_id)
        if document.kind in AGENT_KINDS
    ]


async def run_agent(
    sessions: sessionmaker[Session],
    pack_id: UUID,
    tools: ApTools,
    reader: FieldReader,
    spending: Spending,
) -> AgentRun:
    """Run the agent on the pack's unread documents, unless today's slice of the budget
    is used, then record what happened on the pack. One `invoke_agent` span holds the
    run's model and tool calls."""
    attributes = {"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": AGENT_NAME}
    with child_span(f"invoke_agent {AGENT_NAME}", attributes=attributes) as span:
        run = await _run_on_pack(sessions, pack_id, tools, reader, spending)
        span.set_attribute("money_safe.agent.outcome", "stopped" if run.stopped else "drafted")
        span.set_attribute("money_safe.agent.model_calls", len(run.calls))
    return run


async def _run_on_pack(
    sessions: sessionmaker[Session],
    pack_id: UUID,
    tools: ApTools,
    reader: FieldReader,
    spending: Spending,
) -> AgentRun:
    def find_documents() -> list[DocumentToRead]:
        with sessions() as session:
            return documents_to_read(session, pack_id)

    def is_budget_used_up() -> bool:
        with sessions() as session:
            today = budget_today(session, spending.monthly_budget_usd, datetime.now(UTC))
            return today.is_used_up

    to_read = await anyio.to_thread.run_sync(find_documents)
    if not to_read:
        return AgentRun(drafted=None, stopped="The pack has nothing for the agent.", calls=[])
    if await anyio.to_thread.run_sync(is_budget_used_up):
        run = AgentRun(drafted=None, stopped=SPENDING_CAP_REASON, calls=[])
    else:
        final = await run_graph(tools, reader, first_state(pack_id, to_read))
        run = AgentRun(drafted=final["drafted"], stopped=final["stopped"], calls=final["calls"])
    await anyio.to_thread.run_sync(record_run, sessions, pack_id, run, spending)
    return run


def record_run(
    sessions: sessionmaker[Session], pack_id: UUID, run: AgentRun, spending: Spending | None
) -> None:
    """Count and price the run's model calls and, if it stopped, say why on the pack.
    `spending` is None only for a run that made no call."""
    with sessions() as session:
        pack = session.get_one(Pack, pack_id, with_for_update=True)
        pack.model_calls += len(run.calls)
        if spending is not None:
            record_calls(session, pack_id, spending.price_id, spending.price, run.calls)
        if run.stopped is not None and pack.status != "drafted":
            set_status(pack, "needs_agent", f"The agent stopped: {run.stopped}")
        session.commit()


async def run_configured_agent(pack_id: UUID) -> None:
    """The agent as settings configure it: the real model, through the gateway."""
    settings = get_settings()
    # An empty MODEL_BASE_URL leaves the SDK's own default endpoint.
    model = AsyncOpenAI(base_url=settings.model_base_url or None, api_key=settings.model_api_key)
    sessions = get_sessionmaker()
    try:
        spending = spending_from(settings)
        reader = OpenAIReader(model, settings.model_id, spending.price)
        async with gateway_client(settings.gateway_url, settings.gateway_key) as client:
            await run_agent(sessions, pack_id, ApTools(client), reader, spending)
    # Any failure (gateway down, model timeout) must leave the pack waiting for a person
    # with a reason, not vanish inside a background task.
    except Exception as error:
        logger.exception("The agent couldn't run on pack %s", pack_id)
        reason = f"couldn't run ({type(error).__name__})"
        run = AgentRun(drafted=None, stopped=reason, calls=[])
        await anyio.to_thread.run_sync(record_run, sessions, pack_id, run, None)
