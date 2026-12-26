"""Entering an approved payout by hand: the only way in until the agent and the approval
screen arrive (slices 4 and 5), and the way to run the stack end to end without AI.

The payout row is written already approved, by two named people. The database's
maker-checker constraint refuses it if they are the same person (D19).
"""

from dataclasses import dataclass
from uuid import UUID

from dbos import DBOSClient, EnqueueOptions
from sqlalchemy.orm import Session

from app.payouts.tables import Payout
from app.payouts.workflow import PAYOUT_QUEUE, WORKFLOW_NAME
from app.settings import Settings

APP_NAME = "money-safe-agent"


@dataclass(frozen=True)
class HandEnteredPayout:
    supplier_name: str
    bank_bic: str
    account_number: str
    account_holder_name: str
    amount: int  # Whole rupiah.
    description: str
    drafted_by: str
    approved_by: str


def insert_approved_payout(session: Session, entry: HandEnteredPayout) -> UUID:
    payout = Payout(
        supplier_name=entry.supplier_name,
        bank_bic=entry.bank_bic,
        account_number=entry.account_number,
        account_holder_name=entry.account_holder_name,
        amount=entry.amount,
        description=entry.description,
        status="approved",
        drafted_by=entry.drafted_by,
        approved_by=entry.approved_by,
    )
    session.add(payout)
    session.flush()
    return payout.id


def workflow_id_for(payout_id: UUID) -> str:
    """One workflow id per payout, so enqueueing the same payout twice runs it once."""
    return f"payout-{payout_id}"


def enqueue_payout(settings: Settings, payout_id: UUID) -> None:
    """Hand the payout to the worker through DBOS's queue in Postgres."""
    client = DBOSClient(system_database_url=settings.dbos_database_url, application_name=APP_NAME)
    options: EnqueueOptions = {
        "queue_name": PAYOUT_QUEUE,
        "workflow_name": WORKFLOW_NAME,
        "workflow_id": workflow_id_for(payout_id),
    }
    try:
        client.enqueue(options, str(payout_id))
    finally:
        client.destroy()
