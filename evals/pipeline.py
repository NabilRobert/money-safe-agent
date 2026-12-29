"""One eval pack through the app's own code, then what its payout says.

The pack goes in the way a clerk's upload does: the buyer's records load from the answer
key (`docgen/seed.py`), and the documents go in as files to be read, so no task can pass
by reading the key. Each pack is committed, as the agent's tools server reads in sessions
of its own; the run's database is a throwaway one (`evals/database.py`). The split's
packs have suppliers of their own, so one pack's history can't flag another
(`tests/test_eval_suite.py`).

Two ways to draft (04):
- `code`: as shipped without a model. A pack code can't read stops at `needs_agent`.
- `forced`: the model reads every document, so its own accuracy and cost are measured
  (D21). The agent calls the tools server in-process, not through the gateway; the
  gateway's scan is tested in `tests/test_gateway.py`.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal
from uuid import UUID

from mcp import Client
from openai import AsyncOpenAI
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.agent.reader import FieldReader, OpenAIReader
from app.agent.runner import Spending, run_agent
from app.agent.tools_client import ApTools
from app.checks.flags import eval_flag_of
from app.packs.drafting import draft_pack
from app.packs.tables import Pack
from app.payouts.tables import Payout, PayoutFlag
from app.settings import Settings
from app.spend.tables import ModelCall
from app.tools.server import build_server
from docgen.keys import Pack as AnswerKey
from docgen.render import render_pack
from docgen.seed import load_records, submit_folder
from evals.suite import DraftedPayout

DraftMode = Literal["code", "forced"]
# The ap_staff account that submits every eval pack; it never signs in.
EVAL_SUBMITTER: Final = "eval-runner"


@dataclass(frozen=True)
class PackResult:
    """How drafting one pack ended, and what its model calls used."""

    status: str  # The pack's status afterwards: drafted, needs_agent or unreadable.
    drafted: DraftedPayout | None  # None when no payout was drafted.
    model_calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


def prepare_pack(sessions: sessionmaker[Session], key: AnswerKey, folder: Path) -> None:
    """The eval's own part: render the documents into `folder` and load the buyer's records.
    A failure here is the eval's setup failing (no Pango, no database), not the app."""
    render_pack(key, folder)
    with sessions() as session:
        load_records(session, key)
        session.commit()


def submit_pack(sessions: sessionmaker[Session], folder: Path) -> UUID:
    """The pack's files through the app's intake, as an upload sends them."""
    with sessions() as session:
        pack = submit_folder(session, folder, EVAL_SUBMITTER)
        session.commit()
        return pack.id


def draft_in_code(sessions: sessionmaker[Session], pack_id: UUID) -> None:
    with sessions() as session:
        draft_pack(session, pack_id)
        session.commit()


async def draft_with_model(
    sessions: sessionmaker[Session],
    pack_id: UUID,
    make_reader: Callable[[], FieldReader],
    spending: Spending,
) -> None:
    """The model, on a pack still `received`, so it reads every document (D21).

    The reader is made inside the call: each pack runs in an event loop of its own, and an
    async HTTP client can't outlive the loop it was made in.
    """
    async with Client(build_server(sessions)) as client:
        await run_agent(sessions, pack_id, ApTools(client), make_reader(), spending)


def configured_reader(settings: Settings, spending: Spending) -> Callable[[], FieldReader]:
    """Makes a reader for the model in settings (MODEL_ID, MODEL_BASE_URL, MODEL_API_KEY)."""

    def make_reader() -> FieldReader:
        base_url = settings.model_base_url or None  # Empty: the SDK's own default endpoint.
        client = AsyncOpenAI(base_url=base_url, api_key=settings.model_api_key)
        return OpenAIReader(client, settings.model_id, spending.price)

    return make_reader


def result_of(session: Session, pack_id: UUID) -> PackResult:
    """The pack's status, its payout in the eval's terms, and its model calls' cost."""
    pack = session.get_one(Pack, pack_id)
    usage = session.execute(
        select(
            func.coalesce(func.sum(ModelCall.input_tokens), 0),
            func.coalesce(func.sum(ModelCall.output_tokens), 0),
            func.coalesce(func.sum(ModelCall.cost_microusd), 0),
        ).where(ModelCall.pack_id == pack_id)
    ).one()
    input_tokens, output_tokens, cost_microusd = usage
    return PackResult(
        status=pack.status,
        drafted=drafted_payout(session, pack_id),
        model_calls=pack.model_calls,
        input_tokens=int(input_tokens),
        output_tokens=int(output_tokens),
        cost_usd=int(cost_microusd) / 1_000_000,
    )


def drafted_payout(session: Session, pack_id: UUID) -> DraftedPayout | None:
    payout = session.scalars(select(Payout).where(Payout.pack_id == pack_id)).first()
    if payout is None:
        return None
    codes = session.scalars(select(PayoutFlag.code).where(PayoutFlag.payout_id == payout.id))
    eval_flags: set[str] = set()
    for code in codes:
        eval_flag = eval_flag_of(code)
        if eval_flag is not None:
            eval_flags.add(eval_flag)
    return DraftedPayout(
        decision="hold" if payout.status == "flagged" else "pay",
        amount=payout.amount,
        withholding=payout.withholding,
        account_number=payout.account_number,
        flags=sorted(eval_flags),
    )
