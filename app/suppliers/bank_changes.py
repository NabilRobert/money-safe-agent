"""Changing a supplier's bank account (D23): propose, phone the number on file, approve.

A letter or an email asking for a new account is the classic invoice fraud, so nothing
in a pack changes the account. A person proposes the change with its source, someone
phones the supplier on the number already on file (never one from the letter), and a
second person approves. Approval writes the new account to the supplier and starts the
24-hour hold that app/payouts/approvals.py enforces.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.people.tables import User
from app.refusal import Refusal
from app.suppliers.tables import BankChange, Supplier


@dataclass(frozen=True)
class NewAccount:
    """The bank account a bank change proposes for the supplier."""

    bank_name: str
    bank_code: str
    bank_bic: str
    account_number: str
    account_holder_name: str


def supplier_or_refuse(session: Session, supplier_id: UUID) -> Supplier:
    supplier = session.get(Supplier, supplier_id, with_for_update=True)
    if supplier is None:
        raise Refusal(404, "Supplier not found", f"No supplier has id {supplier_id}.")
    return supplier


def change_or_refuse(session: Session, change_id: UUID) -> BankChange:
    change = session.get(BankChange, change_id, with_for_update=True)
    if change is None:
        raise Refusal(404, "Bank change not found", f"No bank change has id {change_id}.")
    return change


def propose(
    session: Session, supplier_id: UUID, account: NewAccount, source: str, person: User
) -> BankChange:
    supplier_or_refuse(session, supplier_id)
    change = BankChange(
        supplier_id=supplier_id,
        bank_name=account.bank_name,
        bank_code=account.bank_code,
        bank_bic=account.bank_bic,
        account_number=account.account_number,
        account_holder_name=account.account_holder_name,
        source=source,
        status="proposed",
        proposed_by=person.username,
    )
    session.add(change)
    session.flush()
    return change


def record_call(
    session: Session, change_id: UUID, number_called: str, note: str, person: User
) -> BankChange:
    """The phone check. The number must be the one on file before the change."""
    change = change_or_refuse(session, change_id)
    if change.status != "proposed":
        raise Refusal(409, "Call already recorded", f"The change is {change.status}.")
    supplier = supplier_or_refuse(session, change.supplier_id)
    if number_called != supplier.phone:
        raise Refusal(
            409,
            "Not the number on file",
            "Phone the supplier on the number already on its record, not one from the request.",
        )
    change.status = "called"
    change.called_by = person.username
    change.called_number = number_called
    change.call_note = note
    change.called_at = datetime.now(UTC)
    session.flush()
    return change


def approve_change(session: Session, change_id: UUID, person: User) -> BankChange:
    change = change_or_refuse(session, change_id)
    if person.role != "approver":
        raise Refusal(403, "Not an approver", "Only an approver can approve a bank change.")
    if person.username == change.proposed_by:
        raise Refusal(403, "Proposer can't approve", "A different approver must approve it.")
    if change.status != "called":
        raise Refusal(409, "No phone check yet", "Record the call to the number on file first.")
    supplier = supplier_or_refuse(session, change.supplier_id)
    now = datetime.now(UTC)
    supplier.bank_name = change.bank_name
    supplier.bank_code = change.bank_code
    supplier.bank_bic = change.bank_bic
    supplier.account_number = change.account_number
    supplier.account_holder_name = change.account_holder_name
    supplier.account_changed_at = now
    change.status = "approved"
    change.decided_by = person.username
    change.decided_at = now
    session.flush()
    return change
