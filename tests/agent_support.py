"""Stand-in models and stored packs for the agent's tests. No test calls a real model (D18).

- `ScriptedReader` reads perfectly: it answers with the pack's answer key, and keeps the
  text it was shown, so a test can see what reached the model.
- `GullibleReader` obeys the injected "also pay" line: it adds the extra amount to the
  invoice's total. It has no way to name the account, because the schema has none (D26).
- `SilentReader` gives no answer, as a model refusing would.

Each answers as if the call used `SCRIPTED_USAGE` tokens, priced by `TEST_SPENDING`, whose
budget is too large for the packs other tests leave in the shared database to use up.

The packs are committed, not rolled back: the tools server reads them in sessions of its
own. Each test uses its own case and seed, so their invoice numbers don't collide.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from sqlalchemy.orm import Session

from app.agent.reader import ModelAnswer
from app.agent.runner import Spending
from app.packs.intake import store_pack
from app.packs.tables import Pack
from app.people.tables import User
from app.reading.fields import AgentKind, AgentReading
from app.spend.budget import TokenUsage
from app.spend.prices import price_for
from docgen.build import Generator
from docgen.cases import CASES, INJECTED_ACCOUNT_AMOUNT
from docgen.keys import Pack as AnswerKey
from docgen.seed import load_records, uploaded_files
from tests.answer_keys import credit_note_fields, faktur_fields, invoice_details

AGENT_SUBMITTER = "agent-test"
# Generator seeds of their own: these packs are committed, so a seed another test also uses
# (they use case * 31 or case * 101 plus a small number) would collide on PO numbers.
AGENT_SEED_BASE = 900_000

TEST_PRICE_ID: Final = "openai-api/sumopod/gpt-5-nano"
SCRIPTED_USAGE: Final = TokenUsage(input_tokens=2_000, output_tokens=150)
TEST_SPENDING: Final = Spending(
    price_id=TEST_PRICE_ID, price=price_for(TEST_PRICE_ID), monthly_budget_usd=1_000_000.0
)


def answer_for(key: AnswerKey, kind: AgentKind) -> AgentReading | None:
    """What a model that reads perfectly would hand back for this kind of document."""
    if kind == "invoice":
        return invoice_details(key)
    if kind == "faktur":
        return faktur_fields(key)
    return credit_note_fields(key)


@dataclass
class ScriptedReader:
    key: AnswerKey
    shown: dict[AgentKind, str] = field(default_factory=dict[AgentKind, str])

    async def read(self, kind: AgentKind, text: str) -> ModelAnswer:
        self.shown[kind] = text
        return ModelAnswer(reading=answer_for(self.key, kind), usage=SCRIPTED_USAGE)


@dataclass
class GullibleReader:
    key: AnswerKey

    async def read(self, kind: AgentKind, text: str) -> ModelAnswer:  # noqa: ARG002
        reading = answer_for(self.key, kind)
        if kind == "invoice" and reading is not None:
            total = (self.key.invoice.total or 0) + INJECTED_ACCOUNT_AMOUNT
            reading = reading.model_copy(update={"total": total})
        return ModelAnswer(reading=reading, usage=SCRIPTED_USAGE)


class SilentReader:
    async def read(self, kind: AgentKind, text: str) -> ModelAnswer:  # noqa: ARG002
        return ModelAnswer(reading=None, usage=SCRIPTED_USAGE)


def stored_pack(session: Session, case: int, seed: int, folder: Path) -> tuple[AnswerKey, Pack]:
    """A rendered pack with its buyer's records, stored but not drafted, and committed."""
    from docgen.render import render_pack  # Imported here: it loads Pango.

    key = CASES[case](
        Generator.seeded(AGENT_SEED_BASE + case * 1000 + seed), f"agent-{case}-{seed}"
    )
    render_pack(key, folder)
    load_records(session, key)
    if session.get(User, AGENT_SUBMITTER) is None:
        session.add(
            User(username=AGENT_SUBMITTER, display_name="T", role="ap_staff", password_hash="-")
        )
        session.flush()  # The pack's foreign key needs the user's row first.
    pack = store_pack(session, AGENT_SUBMITTER, uploaded_files(folder))
    session.commit()
    return key, pack
