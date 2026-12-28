"""Supplier routes (docs/api.md, "Suppliers", D23): the record, and the three steps of a
bank change: propose, the call to the number on file, and a second person's approval."""

from uuid import UUID

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from app.api.dependencies import SessionDependency
from app.api.problems import ProblemError
from app.api.signed_in import CurrentUser
from app.suppliers.bank_changes import NewAccount, approve_change, propose, record_call
from app.suppliers.tables import BankChange, Supplier

router = APIRouter(prefix="/v1", tags=["suppliers"])


class SupplierView(BaseModel):
    id: UUID
    name: str
    npwp: str | None  # None for a supplier with no NPWP.
    is_pkp: bool
    bank_name: str
    account_number: str
    account_holder_name: str
    account_changed_at: str | None  # ISO time of the last change; None if never changed.


class Proposal(BaseModel):
    bank_name: str = Field(min_length=1)
    bank_code: str = Field(min_length=1)
    bank_bic: str = Field(min_length=8, max_length=11)
    account_number: str = Field(pattern=r"^\d{6,20}$")
    account_holder_name: str = Field(min_length=1)
    source: str = Field(min_length=1, max_length=500)  # Where the request came from.


class Callback(BaseModel):
    number_called: str
    note: str = Field(min_length=1, max_length=2000)


class BankChangeView(BaseModel):
    id: UUID
    supplier_id: UUID
    account_number: str
    status: str
    proposed_by: str
    called_by: str | None  # None until the phone check is recorded.
    decided_by: str | None  # None until approved.


def change_view(change: BankChange) -> BankChangeView:
    return BankChangeView.model_validate(change, from_attributes=True)


@router.get("/suppliers/{supplier_id}")
def get_supplier(supplier_id: UUID, session: SessionDependency, _user: CurrentUser) -> SupplierView:
    supplier = session.get(Supplier, supplier_id)
    if supplier is None:
        raise ProblemError(404, "Supplier not found", f"No supplier has id {supplier_id}.")
    changed_at = supplier.account_changed_at
    return SupplierView(
        id=supplier.id,
        name=supplier.name,
        npwp=supplier.npwp,
        is_pkp=supplier.is_pkp,
        bank_name=supplier.bank_name,
        account_number=supplier.account_number,
        account_holder_name=supplier.account_holder_name,
        account_changed_at=changed_at.isoformat() if changed_at else None,
    )


@router.post("/suppliers/{supplier_id}/bank-changes", status_code=status.HTTP_201_CREATED)
def create_bank_change(
    supplier_id: UUID, body: Proposal, session: SessionDependency, user: CurrentUser
) -> BankChangeView:
    account = NewAccount(
        bank_name=body.bank_name,
        bank_code=body.bank_code,
        bank_bic=body.bank_bic,
        account_number=body.account_number,
        account_holder_name=body.account_holder_name,
    )
    change = propose(session, supplier_id, account, body.source, user)
    session.commit()
    return change_view(change)


@router.post("/bank-changes/{change_id}/callbacks", status_code=status.HTTP_201_CREATED)
def create_callback(
    change_id: UUID, body: Callback, session: SessionDependency, user: CurrentUser
) -> BankChangeView:
    change = record_call(session, change_id, body.number_called, body.note, user)
    session.commit()
    return change_view(change)


@router.post("/bank-changes/{change_id}/approvals", status_code=status.HTTP_201_CREATED)
def create_bank_change_approval(
    change_id: UUID, session: SessionDependency, user: CurrentUser
) -> BankChangeView:
    change = approve_change(session, change_id, user)
    session.commit()
    return change_view(change)
