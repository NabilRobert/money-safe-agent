"""Pack routes (docs/api.md, "Packs"): upload, status, and each document's file.

Each upload field is named for the document's kind, so the person submitting says which
file is the invoice and nothing has to guess.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, File, Response, UploadFile, status
from opentelemetry.trace import SpanKind

from app.api.dependencies import SessionDependency
from app.api.problems import ProblemError
from app.api.signed_in import CurrentUser
from app.packs.intake import MAX_FILE_BYTES, PackRefused, UploadedFile, media_type_of, store_pack
from app.packs.pages import NoSuchPage, page_png
from app.packs.service import PackView, document_of, draft_and_commit, read_pack
from app.packs.tables import DocumentKind
from app.tracing import PACK_ID, span_under

router = APIRouter(prefix="/v1/packs", tags=["packs"])

OptionalFile = Annotated[UploadFile | None, File()]


async def uploaded(kind: DocumentKind, upload: UploadFile | None) -> list[UploadedFile]:
    """The upload field's file, as a list so the fields can be joined; empty if not sent."""
    if upload is None:
        return []
    # One byte over the cap is enough to refuse; the rest is never read.
    content = await upload.read(MAX_FILE_BYTES + 1)
    media_type = media_type_of(content)
    if media_type is None:
        # Not a type we take: keep the client's claim, which `check_files` refuses.
        media_type = upload.content_type or "unknown"
    return [
        UploadedFile(
            kind=kind, filename=upload.filename or kind, media_type=media_type, content=content
        )
    ]


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def submit_pack(  # noqa: PLR0913 - one optional field per document kind.
    session: SessionDependency,
    user: CurrentUser,
    background: BackgroundTasks,
    invoice: Annotated[UploadFile, File()],
    faktur: OptionalFile = None,
    purchase_order: OptionalFile = None,
    delivery_note: OptionalFile = None,
    credit_note: OptionalFile = None,
    account_letter: OptionalFile = None,
) -> PackView:
    files = [
        *await uploaded("invoice", invoice),
        *await uploaded("faktur", faktur),
        *await uploaded("purchase_order", purchase_order),
        *await uploaded("delivery_note", delivery_note),
        *await uploaded("credit_note", credit_note),
        *await uploaded("account_letter", account_letter),
    ]
    # The root of the payout's trace: no parent, whatever the request carried.
    with span_under("receive pack", None, SpanKind.SERVER) as span:
        try:
            pack = store_pack(session, user.username, files)
        except PackRefused as refused:
            raise ProblemError(422, "Pack refused", str(refused)) from refused
        span.set_attribute(PACK_ID, str(pack.id))
        session.commit()
    background.add_task(draft_and_commit, pack.id)
    view = read_pack(session, pack.id)
    assert view is not None  # Just committed.
    return view


@router.get("/{pack_id}")
def get_pack(pack_id: UUID, session: SessionDependency, _user: CurrentUser) -> PackView:
    view = read_pack(session, pack_id)
    if view is None:
        raise ProblemError(404, "Pack not found", f"No pack has id {pack_id}: check the id.")
    return view


@router.get("/{pack_id}/documents/{document_id}/file")
def get_document_file(
    pack_id: UUID, document_id: UUID, session: SessionDependency, _user: CurrentUser
) -> Response:
    document = document_of(session, pack_id, document_id)
    if document is None:
        raise ProblemError(404, "Document not found", f"Pack {pack_id} has no such document.")
    # Download, never render inline, and no type sniffing by the browser.
    headers = {
        "Content-Disposition": f'attachment; filename="{document.id}"',
        "X-Content-Type-Options": "nosniff",
    }
    return Response(document.content, media_type=document.media_type, headers=headers)


@router.get("/{pack_id}/documents/{document_id}/pages/{page_number}")
def get_document_page(
    pack_id: UUID,
    document_id: UUID,
    page_number: int,
    session: SessionDependency,
    _user: CurrentUser,
) -> Response:
    """One page drawn as a PNG, for showing beside the draft (app/packs/pages.py)."""
    document = document_of(session, pack_id, document_id)
    if document is None:
        raise ProblemError(404, "Document not found", f"Pack {pack_id} has no such document.")
    try:
        png = page_png(document.content, document.media_type, page_number)
    except NoSuchPage as missing:
        raise ProblemError(
            404, "Page not found", f"{document.filename} has no page {page_number} to show."
        ) from missing
    # A pack's documents never change, so the browser may keep the page for its session.
    headers = {"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"}
    return Response(png, media_type="image/png", headers=headers)
