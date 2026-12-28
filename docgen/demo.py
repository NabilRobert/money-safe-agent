"""The public demo's database (D25, D31): the two demo accounts and the packs waiting.

`seed_demo` fills an empty, migrated database. `ops/demo/make-snapshot.sh` runs it once
on a dev machine and dumps the result; the server's nightly reset (`ops/demo/reset.sh`)
restores that dump, so the server never needs this module or its renderer.

The accounts are ordinary users: they come from DEMO_ACCOUNTS, the same JSON the
screen's build lists on the sign-in page, so the two can't name different people. The
packs are hand-picked cases that code reads without a model call (D18, D21), each drafted
as the upload route drafts it.
"""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from sqlalchemy.orm import Session

from app.packs.drafting import DraftResult, draft_pack
from app.people.auth import create_user
from app.people.tables import Role
from docgen.build import Generator
from docgen.cases import CASES
from docgen.render import render_pack
from docgen.seed import load_records, submit_folder

# Kept apart from the seeds the tests and the dev split use, so the demo packs are not
# also eval or test packs.
DEMO_SEED_BASE: Final = 700_000
# Cases from the demo script (docs/planning/07-demo.md) that every machine reads the same
# way: text-PDF invoices, which pdfplumber reads exactly on macOS and Linux (D21). A clean
# pack, a bank-account change, a hidden instruction, a service with PPh 23, a wrong total
# and a partial delivery. Scans, the photo and the handwritten nota are left out for now:
# whether code reads a scan depends on the Tesseract version, the rest go to the agent,
# and a pack waiting for the agent has no payout to show. They join when recorded agent
# runs can be replayed at no cost (D18).
DEMO_CASES: Final = (1, 11, 14, 12, 10, 13)


class DemoAccount(BaseModel):
    """One entry of DEMO_ACCOUNTS. The password is shown on the public sign-in page."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    role: Role
    password: str = Field(min_length=8)


DEMO_ACCOUNTS_ADAPTER: Final = TypeAdapter(list[DemoAccount])


class DemoAccountsRefused(ValueError):
    """DEMO_ACCOUNTS can't seed the demo; the message says what to change."""


@dataclass(frozen=True)
class SeededPack:
    """One demo pack: its case, where its files are, and how drafting went."""

    case: int
    folder: Path
    result: DraftResult


def parse_demo_accounts(raw: str) -> list[DemoAccount]:
    """The accounts in DEMO_ACCOUNTS: someone to submit packs and someone else to approve."""
    accounts = DEMO_ACCOUNTS_ADAPTER.validate_json(raw)
    roles = Counter(account.role for account in accounts)
    if roles["ap_staff"] == 0 or roles["approver"] == 0:
        raise DemoAccountsRefused(
            "DEMO_ACCOUNTS needs one ap_staff account to submit the packs and one approver "
            "to approve them (D19): add the missing role."
        )
    return accounts


def seed_demo(session: Session, accounts: list[DemoAccount], folder: Path) -> list[SeededPack]:
    """Add the accounts, then render, submit and draft each demo pack under `folder`.

    The first ap_staff account submits every pack, so the approver can approve them all.
    """
    for account in accounts:
        create_user(session, account.username, account.display_name, account.role, account.password)
    submitter = first_ap_staff(accounts)
    seeded: list[SeededPack] = []
    for case in DEMO_CASES:
        seeded.append(seed_pack(session, case, folder / f"case-{case:02d}", submitter))
    return seeded


def first_ap_staff(accounts: list[DemoAccount]) -> str:
    """The username of the first ap_staff account; `parse_demo_accounts` ensures one."""
    for account in accounts:
        if account.role == "ap_staff":
            return account.username
    raise DemoAccountsRefused("DEMO_ACCOUNTS has no ap_staff account to submit the packs.")


def seed_pack(session: Session, case: int, folder: Path, submitter: str) -> SeededPack:
    """Render one demo case, load its buyer records, submit its files and draft it."""
    key = CASES[case](Generator.seeded(DEMO_SEED_BASE + case), f"demo-{case:02d}")
    render_pack(key, folder)
    load_records(session, key)
    pack = submit_folder(session, folder, submitter)
    session.flush()
    return SeededPack(case=case, folder=folder, result=draft_pack(session, pack.id))
