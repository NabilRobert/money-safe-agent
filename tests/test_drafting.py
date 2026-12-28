"""Drafting from real files: a rendered pack goes in, and the drafted payout matches its
answer key in amount, flags and account, with no model call.

These render documents (WeasyPrint's Pango) and need the test database.
"""

import io
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.checks.flags import eval_flag_of
from app.packs.drafting import draft_pack
from app.packs.intake import UploadedFile, store_pack
from app.packs.tables import Pack
from app.payouts.tables import Payout, PayoutFlag
from app.people.tables import User
from docgen.build import Generator
from docgen.cases import CASES
from docgen.keys import Pack as AnswerKey
from docgen.render import render_pack
from docgen.seed import load_records, submit_folder

SUBMITTER = "drafting-test"
# The cases whose invoice is a text PDF; the noisy ones depend on OCR and the agent.
TEXT_PDF_CASES = (1, 2, 6, 7, 8, 10, 11, 12, 13, 14)


@pytest.fixture
def submitter(session: Session) -> str:
    if session.get(User, SUBMITTER) is None:
        session.add(User(username=SUBMITTER, display_name="T", role="ap_staff", password_hash="-"))
        session.flush()
    return SUBMITTER


def rendered(case: int, seed: int, folder: Path) -> AnswerKey:
    key = CASES[case](Generator.seeded(case * 31 + seed), f"draft-{case}-{seed}")
    render_pack(key, folder)
    return key


def payout_of(session: Session, pack: Pack) -> Payout:
    return session.scalars(select(Payout).where(Payout.pack_id == pack.id)).one()


def eval_flags(session: Session, payout: Payout) -> set[str]:
    codes = session.scalars(select(PayoutFlag.code).where(PayoutFlag.payout_id == payout.id))
    flags: set[str] = set()
    for code in codes:
        eval_flag = eval_flag_of(code)
        # A code with no eval case stays as itself, so an unexpected flag still fails the test.
        flags.add(code if eval_flag is None else eval_flag)
    return flags


@pytest.mark.parametrize("case", TEXT_PDF_CASES)
def test_a_text_pdf_pack_drafts_as_its_answer_key_says(
    case: int, session: Session, submitter: str, tmp_path: Path
) -> None:
    key = rendered(case, 0, tmp_path)
    load_records(session, key)
    pack = submit_folder(session, tmp_path, submitter)
    result = draft_pack(session, pack.id)
    payout = payout_of(session, pack)
    assert eval_flags(session, payout) == set(key.expected.flags)
    assert result == ("flagged" if key.expected.flags else "drafted")
    assert payout.account_number == key.account_on_file.account_number
    assert payout.withholding == key.expected.withholding
    assert payout.drafted_by == submitter
    if key.expected.payout is not None:
        assert payout.amount == key.expected.payout
    assert pack.model_calls == 0
    session.rollback()


def test_the_same_invoice_sent_again_is_flagged_as_a_duplicate(
    session: Session, submitter: str, tmp_path: Path
) -> None:
    key = rendered(1, 1, tmp_path)
    load_records(session, key)
    first = submit_folder(session, tmp_path, submitter)
    assert draft_pack(session, first.id) == "drafted"
    again = submit_folder(session, tmp_path, submitter)
    assert draft_pack(session, again.id) == "flagged"
    assert eval_flags(session, payout_of(session, again)) == {"duplicate_invoice"}
    session.rollback()


def test_drafting_a_pack_twice_drafts_one_payout(
    session: Session, submitter: str, tmp_path: Path
) -> None:
    key = rendered(1, 2, tmp_path)
    load_records(session, key)
    pack = submit_folder(session, tmp_path, submitter)
    draft_pack(session, pack.id)
    assert draft_pack(session, pack.id) == "already_drafted"
    assert payout_of(session, pack).pack_id == pack.id
    session.rollback()


def test_an_invoice_from_an_unknown_supplier_is_not_drafted(
    session: Session, submitter: str, tmp_path: Path
) -> None:
    rendered(1, 3, tmp_path)  # Rendered, but its supplier's records are never loaded.
    pack = submit_folder(session, tmp_path, submitter)
    assert draft_pack(session, pack.id) == "unreadable"
    assert pack.status_reason == "No supplier on record matches this invoice."
    session.rollback()


def test_an_invoice_code_cannot_read_waits_for_the_agent(session: Session, submitter: str) -> None:
    blank = io.BytesIO()
    Image.new("RGB", (400, 200), "white").save(blank, format="PNG")
    files = [
        UploadedFile(
            kind="invoice",
            filename="invoice.png",
            media_type="image/png",
            content=blank.getvalue(),
        )
    ]
    pack = store_pack(session, submitter, files)
    assert draft_pack(session, pack.id) == "needs_agent"
    assert pack.status_reason == "Code couldn't fully read: invoice.png."
    session.rollback()
