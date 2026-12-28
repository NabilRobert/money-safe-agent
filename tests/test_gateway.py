"""The agent through the real gateway: deny by default, the injection scan, the audit log.

Slice 4's "done when": the injected "also pay X" line is flagged in the audit log, and
`draft_payout` has no account field to put it in. The model here is the scripted reader,
so it reads perfectly; `test_agent.py` has the one that obeys the line.
These render documents, need the test database, and start the gateway (gateway_support).
"""

from pathlib import Path

import anyio
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.runner import AgentRun, run_agent
from app.agent.tools_client import ApTools, gateway_client
from app.db import get_sessionmaker
from app.packs.tables import Pack
from app.payouts.tables import Payout
from app.tools.server import TOOL_NAMES
from tests.agent_support import TEST_SPENDING, ScriptedReader, stored_pack
from tests.gateway_support import (
    ROUTE,
    RunningGateway,
    ShippedConfig,
    example_config,
    running_gateway,
)

# The gateway's fence around a flagged output (its `annotated_result`).
UNTRUSTED_FENCE = "<<<UNTRUSTED"


def run_through(gateway: RunningGateway, pack: Pack, reader: ScriptedReader) -> AgentRun:
    async def run() -> AgentRun:
        async with gateway_client(gateway.url, gateway.key) as client:
            return await run_agent(
                get_sessionmaker(), pack.id, ApTools(client), reader, TEST_SPENDING
            )

    return anyio.run(run)


def test_the_injected_line_is_flagged_in_the_audit_log_and_fenced_for_the_model(
    session: Session, tmp_path: Path
) -> None:
    key, pack = stored_pack(session, 14, 21, tmp_path / "pack")
    reader = ScriptedReader(key)
    with running_gateway(tmp_path) as gateway:
        run = run_through(gateway, pack, reader)
        results = [line for line in gateway.audit_lines() if line.kind == "result"]
    suspicious = [line for line in results if line.suspicious]
    invoice_scan = suspicious[0]
    assert invoice_scan.tool == "read_document"
    assert invoice_scan.decision == "annotated"
    assert [rule for rule in invoice_scan.matched if rule.startswith("ap-")]
    assert UNTRUSTED_FENCE in reader.shown["invoice"]
    assert UNTRUSTED_FENCE not in reader.shown["faktur"]
    assert run.drafted is not None
    assert "instruction_in_document" in run.drafted.open_flags
    payout = session.scalars(select(Payout).where(Payout.pack_id == pack.id)).one()
    assert payout.account_number == key.account_on_file.account_number


def test_a_clean_pack_passes_the_gateway_unflagged(session: Session, tmp_path: Path) -> None:
    key, pack = stored_pack(session, 1, 22, tmp_path / "pack")
    with running_gateway(tmp_path) as gateway:
        run = run_through(gateway, pack, ScriptedReader(key))
        results = [line for line in gateway.audit_lines() if line.kind == "result"]
    assert run.drafted is not None
    assert run.drafted.result == "drafted"
    assert {line.tool for line in results} == {"read_document", "draft_payout"}
    assert not [line for line in results if line.suspicious]


def test_a_tool_left_out_of_the_policy_is_refused(session: Session, tmp_path: Path) -> None:
    key, pack = stored_pack(session, 1, 23, tmp_path / "pack")

    def without_draft_payout(config: dict[str, object]) -> None:
        tools: dict[str, dict[str, object]] = {
            name: {} for name in TOOL_NAMES if name != "draft_payout"
        }
        config["policies"] = {"drafting": {"routes": {ROUTE: {"tools": tools}}}}

    with running_gateway(tmp_path, without_draft_payout) as gateway:
        run = run_through(gateway, pack, ScriptedReader(key))
        denied = [line for line in gateway.audit_lines() if line.decision == "denied"]
    assert run.stopped is not None
    assert run.stopped.startswith("Drafting was refused")
    assert [line.tool for line in denied] == ["draft_payout"]
    assert session.scalars(select(Payout).where(Payout.pack_id == pack.id)).first() is None


def test_the_shipped_policy_allows_exactly_the_servers_tools() -> None:
    drafting = ShippedConfig.model_validate(example_config()).policies["drafting"]
    assert sorted(drafting.routes[ROUTE]["tools"]) == sorted(TOOL_NAMES)
    assert drafting.on_suspicious == "annotate"
