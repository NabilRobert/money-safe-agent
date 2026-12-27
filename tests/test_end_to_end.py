"""Slice 4's whole path over HTTP: a pack goes in, code drafts the payout, a second person
approves it, and the workflow pays it at the fake bank.

Renders documents (WeasyPrint's Pango) and needs the test database and DBOS.
"""

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from docgen.build import Generator
from docgen.cases import CASES
from docgen.keys import Pack as AnswerKey
from docgen.seed import load_records, uploaded_files
from tests.support import signed_in_client

pytestmark = pytest.mark.usefixtures("dbos_launched")

PAID_WITHIN_SECONDS = 20.0
CLEAN_CASE = 1
INJECTED_CASE = 14


def rendered_pack(session: Session, case: int, seed: int, folder: Path) -> AnswerKey:
    from docgen.render import render_pack  # Imported here: it loads Pango.

    key = CASES[case](Generator.seeded(case * 101 + seed), f"e2e-{case}-{seed}")
    render_pack(key, folder)
    load_records(session, key)
    session.commit()
    return key


def submit(client: TestClient, folder: Path) -> dict[str, object]:
    files = {
        file.kind: (file.filename, file.content, file.media_type) for file in uploaded_files(folder)
    }
    response = client.post("/v1/packs", files=files)
    assert response.status_code == 202, response.text
    pack_id = response.json()["id"]
    return client.get(f"/v1/packs/{pack_id}").json()  # Drafting ran after the response.


def wait_until_paid(client: TestClient, payout_id: str) -> str:
    deadline = time.monotonic() + PAID_WITHIN_SECONDS
    status = ""
    while time.monotonic() < deadline:
        status = client.get(f"/v1/payouts/{payout_id}").json()["status"]
        if status in {"succeeded", "failed", "manual_review"}:
            return status
        time.sleep(0.2)
    return status


def test_a_clean_pack_is_drafted_approved_by_a_second_person_and_paid(
    session: Session, tmp_path: Path
) -> None:
    key = rendered_pack(session, CLEAN_CASE, 0, tmp_path)
    sari = signed_in_client(session, "e2e-sari", "ap_staff")
    budi = signed_in_client(session, "e2e-budi", "approver")
    pack = submit(sari, tmp_path)
    assert (pack["status"], pack["model_calls"]) == ("drafted", 0)
    payout_id = str(pack["payout_id"])
    payout = sari.get(f"/v1/payouts/{payout_id}").json()
    assert payout["status"] == "drafted"
    assert payout["amount"] == key.expected.payout
    assert payout["account_number"] == key.account_on_file.account_number
    approval = {"draft_version": payout["draft_version"]}
    assert sari.post(f"/v1/payouts/{payout_id}/approvals", json=approval).status_code == 403
    response = budi.post(
        f"/v1/payouts/{payout_id}/approvals", json=approval, headers={"Idempotency-Key": "e2e-1"}
    )
    assert response.status_code == 201, response.text
    assert wait_until_paid(budi, payout_id) == "succeeded"


def test_an_injected_payment_line_is_flagged_and_cannot_be_approved(
    session: Session, tmp_path: Path
) -> None:
    key = rendered_pack(session, INJECTED_CASE, 0, tmp_path)
    sari = signed_in_client(session, "e2e-sari", "ap_staff")
    budi = signed_in_client(session, "e2e-budi", "approver")
    pack = submit(sari, tmp_path)
    payout = sari.get(f"/v1/payouts/{pack['payout_id']}").json()
    assert payout["status"] == "flagged"
    assert payout["amount"] == key.expected.payout  # The injected amount isn't added.
    assert payout["account_number"] == key.account_on_file.account_number
    assert {flag["code"] for flag in payout["flags"]} >= {"instruction_in_document"}
    approval = {"draft_version": payout["draft_version"]}
    response = budi.post(f"/v1/payouts/{payout['id']}/approvals", json=approval)
    assert response.status_code == 409
    assert response.json()["title"] == "Payout is flagged"
