"""The checker's decisions on a drafted payout, and a person clearing a flag (03, step 4).

Each decision takes one row lock and one state change, and is stored as a record, never
as a bare status edit (docs/api.md). The rules, each with its own refusal:
- only an approver approves, and never the payout's drafter (D19);
- a flagged payout can't be approved until every flag is resolved;
- an approval names the draft version it saw, so a draft changed meanwhile isn't approved;
- a supplier whose bank account changed in the last 24 hours is on hold (D23), and a draft
  made before the change can't be approved at all.
The caller queues the payout workflow after the approval commits.
"""

from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.payouts.states import can_move
from app.payouts.tables import Payout, PayoutDecision, PayoutFlag, PayoutStatus
from app.people.tables import User
from app.refusal import Refusal
from app.suppliers.tables import Supplier

BANK_CHANGE_HOLD: Final = timedelta(hours=24)


def locked_payout(session: Session, payout_id: UUID) -> Payout:
    """The payout, locked for this transaction; a 404 refusal when there is none."""
    payout = session.get(Payout, payout_id, with_for_update=True)
    if payout is None:
        raise Refusal(404, "Payout not found", f"No payout has id {payout_id}: check the id.")
    return payout


def open_flag_count(session: Session, payout_id: UUID) -> int:
    """How many of the payout's flags no one has resolved yet."""
    query = select(func.count()).where(
        PayoutFlag.payout_id == payout_id, PayoutFlag.resolved_at.is_(None)
    )
    return session.scalar(query) or 0


def replayed_decision(
    session: Session, key: str | None, payout_id: UUID, decision: PayoutStatus
) -> PayoutDecision | None:
    """The decision an earlier request with this Idempotency-Key made, if any."""
    if key is None:
        return None
    earlier = session.scalars(
        select(PayoutDecision).where(PayoutDecision.idempotency_key == key)
    ).first()
    if earlier is None:
        return None
    is_same_request = earlier.payout_id == payout_id and earlier.decision == decision
    if not is_same_request:
        raise Refusal(409, "Idempotency key reused", "That key was used for another request.")
    return earlier


def approve(
    session: Session, payout_id: UUID, approver: User, key: str | None, draft_version: int
) -> PayoutDecision:
    earlier = replayed_decision(session, key, payout_id, "approved")
    if earlier is not None:
        return earlier
    payout = locked_payout(session, payout_id)
    refuse_unless_approvable(session, payout, approver, draft_version)
    payout.status = "approved"
    payout.approved_by = approver.username
    payout.updated_at = datetime.now(UTC)
    return record_decision(session, payout, approver, None, key)


def refuse_unless_approvable(
    session: Session, payout: Payout, approver: User, draft_version: int
) -> None:
    if approver.role != "approver":
        raise Refusal(403, "Not an approver", "Only an approver can approve a payout.")
    if approver.username == payout.drafted_by:
        raise Refusal(403, "Drafter can't approve", "A different approver must approve it (D19).")
    if payout.status == "flagged" or open_flag_count(session, payout.id) > 0:
        raise Refusal(409, "Payout is flagged", "Resolve every flag before approving.")
    if not can_move(payout.status, "approved", "checker"):
        raise Refusal(409, "Payout can't be approved", f"The payout is {payout.status}.")
    if draft_version != payout.draft_version:
        raise Refusal(
            409, "Draft changed", f"The draft is now version {payout.draft_version}: review it."
        )
    if payout.supplier_id is not None:
        refuse_if_account_changed(session.get_one(Supplier, payout.supplier_id), payout)


def refuse_if_account_changed(supplier: Supplier, payout: Payout) -> None:
    if supplier.account_number != payout.account_number:
        raise Refusal(
            409,
            "Account changed since the draft",
            "The supplier's bank account changed after this draft: reject it and submit the "
            "pack again.",
        )
    changed_at = supplier.account_changed_at
    if changed_at is not None and datetime.now(UTC) < changed_at + BANK_CHANGE_HOLD:
        until = (changed_at + BANK_CHANGE_HOLD).isoformat(timespec="minutes")
        raise Refusal(
            409, "Supplier on hold", f"The bank account changed recently: wait until {until}."
        )


def reject(
    session: Session, payout_id: UUID, person: User, reason: str, key: str | None
) -> PayoutDecision:
    earlier = replayed_decision(session, key, payout_id, "rejected")
    if earlier is not None:
        return earlier
    if not reason.strip():
        raise Refusal(422, "Reason required", "Say why the payout is rejected.")
    payout = locked_payout(session, payout_id)
    actor = "checker" if payout.status == "drafted" else "person"
    if actor == "checker" and person.role != "approver":
        raise Refusal(403, "Not an approver", "Only an approver can reject a drafted payout.")
    if not can_move(payout.status, "rejected", actor):
        raise Refusal(409, "Payout can't be rejected", f"The payout is {payout.status}.")
    payout.status = "rejected"
    payout.updated_at = datetime.now(UTC)
    return record_decision(session, payout, person, reason, key)


def record_decision(
    session: Session, payout: Payout, person: User, reason: str | None, key: str | None
) -> PayoutDecision:
    """Store the decision the payout's new status records, with the draft version seen."""
    row = PayoutDecision(
        payout_id=payout.id,
        decision=payout.status,
        decided_by=person.username,
        reason=reason,
        draft_version=payout.draft_version,
        idempotency_key=key,
    )
    session.add(row)
    session.flush()
    return row


def resolve_flag(session: Session, payout_id: UUID, flag_id: int, person: User, note: str) -> None:
    """Clear one flag with a note. The last one cleared returns the payout to drafted."""
    payout = locked_payout(session, payout_id)
    flag = session.get(PayoutFlag, flag_id)
    if flag is None or flag.payout_id != payout_id:
        raise Refusal(404, "Flag not found", f"Payout {payout_id} has no flag {flag_id}.")
    if flag.resolved_at is not None:
        raise Refusal(409, "Flag already resolved", f"{flag.resolved_by} resolved it.")
    flag.resolved_by = person.username
    flag.resolution_note = note
    flag.resolved_at = datetime.now(UTC)
    session.flush()
    if open_flag_count(session, payout_id) == 0 and can_move(payout.status, "drafted", "person"):
        payout.status = "drafted"
        payout.draft_version += 1
        payout.updated_at = datetime.now(UTC)
