"""Running the agent on one pack: code picks what to read, the graph reads it, code records.

The pack's documents with no stored reading are the agent's (`unread_documents`): after
the ladder, those are the ones code couldn't read. Before the ladder (a pack still
`received`), that is every document, which is how the eval forces the model to read a
whole pack (D21). Account letters stay with code, which reads them even here.

Every model call is counted on the pack, the headline being how many packs need none (D21).
A run that stops early, or can't run at all, leaves the pack in `needs_agent` with the
reason: it fails towards a person, never towards a payout.
"""

import logging
from dataclasses import dataclass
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
from app.settings import get_settings
from app.tools.drafting import DraftView

logger = logging.getLogger(__name__)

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
    model_calls: int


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
    sessions: sessionmaker[Session], pack_id: UUID, tools: ApTools, reader: FieldReader
) -> AgentRun:
    def find_documents() -> list[DocumentToRead]:
        with sessions() as session:
            return documents_to_read(session, pack_id)

    to_read = await anyio.to_thread.run_sync(find_documents)
    if not to_read:
        return AgentRun(drafted=None, stopped="The pack has nothing for the agent.", model_calls=0)
    final = await run_graph(tools, reader, first_state(pack_id, to_read))
    run = AgentRun(
        drafted=final["drafted"], stopped=final["stopped"], model_calls=final["model_calls"]
    )
    await anyio.to_thread.run_sync(record_run, sessions, pack_id, run)
    return run


def record_run(sessions: sessionmaker[Session], pack_id: UUID, run: AgentRun) -> None:
    """Count the run's model calls on the pack and, if it stopped, say why on the pack."""
    with sessions() as session:
        pack = session.get_one(Pack, pack_id, with_for_update=True)
        pack.model_calls += run.model_calls
        if run.stopped is not None and pack.status != "drafted":
            set_status(pack, "needs_agent", f"The agent stopped: {run.stopped}")
        session.commit()


async def run_configured_agent(pack_id: UUID) -> None:
    """The agent as settings configure it: the real model, through the gateway."""
    settings = get_settings()
    # An empty MODEL_BASE_URL leaves the SDK's own default endpoint.
    model = AsyncOpenAI(base_url=settings.model_base_url or None, api_key=settings.model_api_key)
    reader = OpenAIReader(model, settings.model_id)
    sessions = get_sessionmaker()
    try:
        async with gateway_client(settings.gateway_url, settings.gateway_key) as client:
            await run_agent(sessions, pack_id, ApTools(client), reader)
    # Any failure (gateway down, model timeout) must leave the pack waiting for a person
    # with a reason, not vanish inside a background task.
    except Exception as error:
        logger.exception("The agent couldn't run on pack %s", pack_id)
        reason = f"couldn't run ({type(error).__name__})"
        run = AgentRun(drafted=None, stopped=reason, model_calls=0)
        await anyio.to_thread.run_sync(record_run, sessions, pack_id, run)
