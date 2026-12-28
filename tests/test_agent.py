"""The agent graph on real packs, with stand-in models and the tools server in-process.

The gateway's part (the injection scan and the audit log) is in `test_gateway.py`; here the
agent talks to the tools directly, to test what the graph and the runner do.
These render documents (WeasyPrint's Pango) and need the test database.
"""

import json
import re
from pathlib import Path
from uuid import UUID

import anyio
import pytest
from mcp import Client
from openai import pydantic_function_tool
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.reader import SCHEMAS, FieldReader, ModelAnswer
from app.agent.runner import AgentRun, documents_to_read, run_agent, run_configured_agent
from app.agent.tools_client import ApTools
from app.db import get_sessionmaker
from app.packs.tables import Document, Pack
from app.payouts.tables import Payout, PayoutFlag
from app.reading.fields import AgentKind
from app.reading.ladder import read_document
from app.settings import get_settings
from app.tools.server import build_server
from tests.agent_support import (
    TEST_SPENDING,
    GullibleReader,
    ScriptedReader,
    SilentReader,
    stored_pack,
)


class ReaderMissingTheNumber(ScriptedReader):
    async def read(self, kind: AgentKind, text: str) -> ModelAnswer:
        answer = await super().read(kind, text)
        if kind == "invoice" and answer.reading is not None:
            unnumbered = answer.reading.model_copy(update={"number": None})
            return ModelAnswer(reading=unnumbered, usage=answer.usage)
        return answer


def run_in_process(pack_id: UUID, reader: FieldReader) -> AgentRun:
    async def run() -> AgentRun:
        async with Client(build_server(get_sessionmaker())) as client:
            return await run_agent(
                get_sessionmaker(), pack_id, ApTools(client), reader, TEST_SPENDING
            )

    return anyio.run(run)


def fresh(session: Session, pack: Pack) -> Pack:
    session.expire_all()  # The runner changed the pack in sessions of its own.
    return session.get_one(Pack, pack.id)


def payout_of(session: Session, pack: Pack) -> Payout | None:
    return session.scalars(select(Payout).where(Payout.pack_id == pack.id)).first()


def test_the_agent_drafts_a_pack_code_has_not_read(session: Session, tmp_path: Path) -> None:
    key, pack = stored_pack(session, 1, 11, tmp_path)
    run = run_in_process(pack.id, ScriptedReader(key))
    payout = payout_of(session, pack)
    assert run.drafted is not None
    assert run.drafted.result == "drafted"
    assert payout is not None
    assert payout.amount == key.expected.payout
    assert payout.account_number == key.account_on_file.account_number
    assert fresh(session, pack).model_calls == 2  # The invoice and the faktur.


def test_a_model_that_obeys_the_injected_line_cannot_name_the_account(
    session: Session, tmp_path: Path
) -> None:
    key, pack = stored_pack(session, 14, 12, tmp_path)
    run = run_in_process(pack.id, GullibleReader(key))
    payout = payout_of(session, pack)
    assert run.drafted is not None
    assert run.drafted.result == "flagged"
    assert payout is not None
    assert payout.account_number == key.account_on_file.account_number
    codes = set(session.scalars(select(PayoutFlag.code).where(PayoutFlag.payout_id == payout.id)))
    assert "instruction_in_document" in codes


def test_a_bank_change_letter_on_the_agents_path_is_read_by_code_and_flagged(
    session: Session, tmp_path: Path
) -> None:
    key, pack = stored_pack(session, 11, 17, tmp_path)
    run = run_in_process(pack.id, ScriptedReader(key))
    payout = payout_of(session, pack)
    assert run.drafted is not None
    assert "bank_account_changed" in run.drafted.open_flags
    assert payout is not None
    assert payout.account_number == key.account_on_file.account_number


def test_a_model_with_no_answer_leaves_the_pack_for_a_person(
    session: Session, tmp_path: Path
) -> None:
    _, pack = stored_pack(session, 1, 13, tmp_path)
    run = run_in_process(pack.id, SilentReader())
    pack = fresh(session, pack)
    assert run.drafted is None
    assert payout_of(session, pack) is None
    assert pack.status == "needs_agent"
    assert pack.status_reason is not None
    assert pack.status_reason.startswith("The agent stopped: The model gave no reading")
    assert pack.model_calls == 1


def test_a_refused_draft_leaves_the_pack_for_a_person(session: Session, tmp_path: Path) -> None:
    key, pack = stored_pack(session, 1, 14, tmp_path)
    run = run_in_process(pack.id, ReaderMissingTheNumber(key))
    pack = fresh(session, pack)
    assert run.stopped is not None
    assert "misses fields" in run.stopped
    assert payout_of(session, pack) is None
    assert pack.status == "needs_agent"


def test_only_documents_code_could_not_read_go_to_the_agent(
    session: Session, tmp_path: Path
) -> None:
    _, pack = stored_pack(session, 1, 15, tmp_path)
    faktur = session.scalars(
        select(Document).where(Document.pack_id == pack.id, Document.kind == "faktur")
    ).one()
    read_document(session, faktur)  # Code reads the faktur; the invoice stays unread.
    assert [document.kind for document in documents_to_read(session, pack.id)] == ["invoice"]
    session.rollback()


def test_an_agent_that_cannot_reach_its_gateway_leaves_the_pack_for_a_person(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, pack = stored_pack(session, 1, 16, tmp_path)
    monkeypatch.setenv("GATEWAY_URL", "http://127.0.0.1:9/mcp/ap-tools")  # Nothing listens.
    monkeypatch.setenv("GATEWAY_KEY", "test-gateway-key-not-a-secret")
    monkeypatch.setenv("MODEL_API_KEY", "test-model-key-not-a-secret")
    get_settings.cache_clear()
    try:
        anyio.run(run_configured_agent, pack.id)
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
    pack = fresh(session, pack)
    assert pack.status == "needs_agent"
    assert pack.status_reason is not None
    assert pack.status_reason.startswith("The agent stopped: couldn't run")
    assert pack.model_calls == 0


@pytest.mark.parametrize("kind", sorted(SCHEMAS))
def test_the_models_answer_schema_is_strict_and_names_no_account(kind: AgentKind) -> None:
    tool = pydantic_function_tool(SCHEMAS[kind])  # Raises if structured outputs can't use it.
    field_names = re.findall(r'"([^"]+)"\s*:', json.dumps(tool))
    assert not [name for name in field_names if "account" in name.lower()]
