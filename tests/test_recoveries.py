"""Money owed back: POST /v1/recoveries and its repayment (D39).

Each payout here is the worked example, already paid, with a reconciliation finding
seeded as the nightly run writes it.
"""

from datetime import date
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.payouts.attempts import open_attempt
from app.payouts.progress import send_to_manual_review
from app.reconcile.period import wib_day
from app.reconcile.tables import MismatchKind, ReconciliationMismatch, ReconciliationRun
from tests.support import (
    EXAMPLE_AMOUNT,
    account_balances,
    add_approved_payout,
    new_account_number,
    posted_events,
    signed_in_client,
)

REASON = "Two transactions on the dashboard"


def paid_payout(session: Session) -> UUID:
    """The example payout with its first attempt paid, as a reviewer settles it."""
    payout_id = add_approved_payout(session, account_number=new_account_number())
    open_attempt(session, payout_id)
    send_to_manual_review(session, payout_id, "sending failed: the provider answered HTTP 503")
    session.commit()
    verdict = {"verdict": "succeeded", "reason": "Dashboard: paid"}
    client = signed_in_client(session, "rina")
    client.post(f"/v1/payouts/{payout_id}/reviews", json=verdict).raise_for_status()
    return payout_id


def add_findings(
    session: Session,
    payout_id: UUID,
    overpaid: list[int | None],
    kind: MismatchKind = "duplicate_payout",
) -> int:
    """One run with a finding per amount under attempt 1; returns the first one's id."""
    period = wib_day(date(2026, 12, 27))
    run = ReconciliationRun(
        period_starts_at=period.starts_at,
        period_ends_before=period.ends_before,
        provider_transactions=len(overpaid),
        provider_money_out=0,
        books_money_out=0,
        fees_booked=0,
    )
    session.add(run)
    session.flush()
    findings = [
        ReconciliationMismatch(
            run_id=run.id,
            kind=kind,
            reference_id=f"{payout_id}-1",
            payout_id=payout_id,
            provider_transaction_id=f"txn_{number}",
            detail="Seeded.",
            overpaid=amount,
        )
        for number, amount in enumerate(overpaid)
    ]
    session.add_all(findings)
    session.commit()
    return findings[0].id


def post_recovery(client: TestClient, mismatch_id: int) -> dict[str, object]:
    response = client.post("/v1/recoveries", json={"mismatch_id": mismatch_id, "reason": REASON})
    return {"status": response.status_code, **response.json()}


def test_a_recovery_books_the_second_payment_as_owed_by_the_supplier(session: Session) -> None:
    payout_id = paid_payout(session)
    mismatch_id = add_findings(session, payout_id, [EXAMPLE_AMOUNT])
    answer = post_recovery(signed_in_client(session, "rina"), mismatch_id)
    assert (answer["status"], answer["amount"]) == (201, EXAMPLE_AMOUNT)
    assert posted_events(session, payout_id) == ["reserved", "settled", "overpaid"]
    balances = account_balances(session, payout_id)
    assert balances["piutang_supplier"] == EXAMPLE_AMOUNT
    assert balances["saldo_provider"] == -2 * EXAMPLE_AMOUNT


def test_one_recovery_covers_every_extra_payment_of_the_reference(session: Session) -> None:
    payout_id = paid_payout(session)
    mismatch_id = add_findings(session, payout_id, [EXAMPLE_AMOUNT, EXAMPLE_AMOUNT])
    answer = post_recovery(signed_in_client(session, "rina"), mismatch_id)
    assert answer["amount"] == 2 * EXAMPLE_AMOUNT


def test_a_repayment_moves_the_money_from_owed_to_the_bank(session: Session) -> None:
    payout_id = paid_payout(session)
    client = signed_in_client(session, "rina")
    recovery = post_recovery(client, add_findings(session, payout_id, [EXAMPLE_AMOUNT]))
    url = f"/v1/recoveries/{recovery['id']}/repayments"
    repaid = client.post(url, json={"note": "Bank line 27/12"})
    assert repaid.status_code == 201
    assert repaid.json()["received_by"] == "rina"
    balances = account_balances(session, payout_id)
    assert (balances["piutang_supplier"], balances["bank"]) == (0, EXAMPLE_AMOUNT)
    assert client.post(url, json={"note": "again"}).status_code == 409
    listed = client.get("/v1/recoveries").json()
    assert [row["repayment_note"] for row in listed if row["id"] == recovery["id"]] == [
        "Bank line 27/12"
    ]


def test_a_second_recovery_of_the_same_attempt_is_refused(session: Session) -> None:
    payout_id = paid_payout(session)
    client = signed_in_client(session, "rina")
    post_recovery(client, add_findings(session, payout_id, [EXAMPLE_AMOUNT]))
    again = post_recovery(client, add_findings(session, payout_id, [EXAMPLE_AMOUNT]))
    assert (again["status"], again["title"]) == (409, "Already booked")
    assert posted_events(session, payout_id).count("overpaid") == 1


def test_a_finding_without_money_to_recover_is_refused(session: Session) -> None:
    payout_id = paid_payout(session)
    mismatch_id = add_findings(session, payout_id, [None], "fee_difference")
    answer = post_recovery(signed_in_client(session, "rina"), mismatch_id)
    assert (answer["status"], answer["title"]) == (409, "Nothing to recover")


def test_only_an_approver_books_a_recovery(session: Session) -> None:
    payout_id = paid_payout(session)
    mismatch_id = add_findings(session, payout_id, [EXAMPLE_AMOUNT])
    answer = post_recovery(signed_in_client(session, "dewi", role="ap_staff"), mismatch_id)
    assert answer["status"] == 403
    assert posted_events(session, payout_id) == ["reserved", "settled"]


@pytest.mark.parametrize("path", ["/v1/recoveries", "/v1/recoveries/999999/repayments"])
def test_an_unknown_id_is_not_found(session: Session, path: str) -> None:
    body = {"mismatch_id": 999_999, "reason": REASON, "note": REASON}
    assert signed_in_client(session, "rina").post(path, json=body).status_code == 404
