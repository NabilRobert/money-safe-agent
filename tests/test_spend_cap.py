"""The cost cap in the database: each model call is priced and stored, and once today's
slice is used the agent makes no call (D14). Stand-in models only (D18)."""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import anyio
from mcp import Client
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.reader import FieldReader
from app.agent.runner import AgentRun, Spending, run_agent
from app.agent.tools_client import ApTools
from app.db import get_sessionmaker
from app.packs.tables import Pack
from app.reconcile.period import JAKARTA
from app.spend.budget import SPENDING_CAP_REASON, budget_today
from app.spend.tables import ModelCall
from app.tools.server import build_server
from tests.agent_support import SCRIPTED_USAGE, TEST_SPENDING, ScriptedReader, stored_pack

# 2,000 input and 150 output tokens on gpt-5-nano (tests/test_spend_prices.py).
SCRIPTED_CALL_COST = 160


def run_with(pack_id: UUID, reader: FieldReader, spending: Spending) -> AgentRun:
    async def run() -> AgentRun:
        async with Client(build_server(get_sessionmaker())) as client:
            return await run_agent(get_sessionmaker(), pack_id, ApTools(client), reader, spending)

    return anyio.run(run)


def calls_for(session: Session, pack_id: UUID) -> list[ModelCall]:
    return list(session.scalars(select(ModelCall).where(ModelCall.pack_id == pack_id)))


def add_call(session: Session, pack_id: UUID, called_at: datetime, cost: int) -> None:
    session.add(
        ModelCall(
            pack_id=pack_id,
            price_id=TEST_SPENDING.price_id,
            input_tokens=0,
            output_tokens=0,
            cost_microusd=cost,
            called_at=called_at,
        )
    )


def test_each_model_call_is_stored_with_its_cost(session: Session, tmp_path: Path) -> None:
    key, pack = stored_pack(session, 1, 71, tmp_path)
    run = run_with(pack.id, ScriptedReader(key), TEST_SPENDING)
    assert run.calls == [SCRIPTED_USAGE, SCRIPTED_USAGE]  # The invoice and the faktur.
    stored = calls_for(session, pack.id)
    assert [call.cost_microusd for call in stored] == [SCRIPTED_CALL_COST, SCRIPTED_CALL_COST]
    assert {call.price_id for call in stored} == {TEST_SPENDING.price_id}


def test_no_call_is_made_once_todays_slice_is_used(session: Session, tmp_path: Path) -> None:
    key, pack = stored_pack(session, 1, 72, tmp_path)
    reader = ScriptedReader(key)
    run = run_with(pack.id, reader, replace(TEST_SPENDING, monthly_budget_usd=0.0))
    assert run.stopped == SPENDING_CAP_REASON
    assert reader.shown == {}  # The model was never asked.
    assert calls_for(session, pack.id) == []
    session.expire_all()
    stopped = session.get_one(Pack, pack.id)
    assert stopped.status == "needs_agent"
    assert stopped.status_reason is not None and SPENDING_CAP_REASON in stopped.status_reason


def test_budget_sums_this_wib_month_and_day_apart(session: Session, tmp_path: Path) -> None:
    _, pack = stored_pack(session, 1, 73, tmp_path)
    # A March long past, so no other test's calls fall in it.
    add_call(session, pack.id, datetime(1999, 2, 28, 23, 0, tzinfo=JAKARTA), 1_000)  # Last month.
    add_call(session, pack.id, datetime(1999, 3, 1, 0, 0, tzinfo=JAKARTA), 300)
    add_call(session, pack.id, datetime(1999, 3, 14, 23, 59, tzinfo=JAKARTA), 200)
    add_call(session, pack.id, datetime(1999, 3, 15, 0, 0, tzinfo=JAKARTA), 50)  # Today.
    add_call(session, pack.id, datetime(1999, 3, 16, 0, 0, tzinfo=JAKARTA), 7)  # Tomorrow.
    session.commit()
    now = datetime(1999, 3, 15, 6, 0, tzinfo=UTC)  # 13:00 WIB on the 15th.
    today = budget_today(session, monthly_budget_usd=2.0, now=now)
    assert (today.spent_before_today, today.spent_today, today.days_left) == (500, 50, 17)
    assert today.slice == (2_000_000 - 500) // 17
