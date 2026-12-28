"""The reconciliation routes: runs newest first with their counts, and one run's mismatches."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.main import api
from app.reconcile.period import wib_day
from app.reconcile.tables import ReconciliationMismatch, ReconciliationRun
from tests.support import signed_in_client

pytestmark = pytest.mark.usefixtures("dbos_launched")


def add_run(session: Session, mismatch_kinds: list[str]) -> int:
    """A stored run for 2026-12-27 WIB with one mismatch of each kind, none of them ours."""
    period = wib_day(date(2026, 12, 27))
    run = ReconciliationRun(
        period_starts_at=period.starts_at,
        period_ends_before=period.ends_before,
        provider_transactions=3,
        provider_money_out=83_325,
        books_money_out=55_550,
        fees_booked=2,
    )
    session.add(run)
    session.flush()
    for number, kind in enumerate(mismatch_kinds):
        session.add(
            ReconciliationMismatch(
                run_id=run.id,
                kind=kind,
                reference_id=f"not-ours-{number}",
                payout_id=None,
                provider_transaction_id=f"txn_{number}",
                detail=f"Seeded {kind}.",
            )
        )
    session.commit()
    return run.id


def test_runs_are_listed_newest_first_with_their_mismatch_counts(session: Session) -> None:
    older = add_run(session, [])
    newer = add_run(session, ["not_in_books", "fee_difference"])
    runs = signed_in_client(session, "reader").get("/v1/reconciliation/runs").json()
    assert [run["id"] for run in runs[:2]] == [newer, older]
    assert runs[0]["mismatches"] == 2
    assert runs[1]["mismatches"] == 0
    assert (runs[0]["provider_money_out"], runs[0]["books_money_out"]) == (83_325, 55_550)


def test_runs_limit_caps_how_many_are_listed(session: Session) -> None:
    add_run(session, [])
    add_run(session, [])
    response = signed_in_client(session, "reader").get("/v1/reconciliation/runs?limit=1")
    assert len(response.json()) == 1


def test_mismatches_are_listed_in_the_order_found(session: Session) -> None:
    run_id = add_run(session, ["not_in_books", "fee_difference"])
    client = signed_in_client(session, "reader")
    found = client.get(f"/v1/reconciliation/runs/{run_id}/mismatches").json()
    assert [mismatch["kind"] for mismatch in found] == ["not_in_books", "fee_difference"]
    assert found[0]["payout_id"] is None


def test_mismatches_of_an_unknown_run_is_a_problem_response(session: Session) -> None:
    response = signed_in_client(session, "reader").get("/v1/reconciliation/runs/0/mismatches")
    assert response.status_code == 404
    assert response.json()["title"] == "Run not found"


def test_reconciliation_routes_need_sign_in() -> None:
    assert TestClient(api).get("/v1/reconciliation/runs").status_code == 401
