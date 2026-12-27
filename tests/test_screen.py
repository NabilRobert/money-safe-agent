"""What the approval screen needs from the server: each document's pages as plain images,
the pack behind a payout, and the built screen served with its security headers."""

import io
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session

from app.api.screen import screen_files
from app.packs.drafting import draft_pack
from app.packs.pages import MAX_PAGE_ASPECT, PAGE_WIDTH_PIXELS, NoSuchPage, page_count, page_png
from tests.agent_support import stored_pack
from tests.support import signed_in_client

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
# A seed the agent's own tests don't use, so this pack's PO numbers are its own.
SCREEN_SEED = 90


def image_bytes(width: int, height: int, image_format: str, pages: int = 1) -> bytes:
    buffer = io.BytesIO()
    first, *rest = [Image.new("RGB", (width, height), "white") for _ in range(pages)]
    first.save(buffer, format=image_format, save_all=True, append_images=rest)
    return buffer.getvalue()


def size_of(png: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(png)) as image:
        return image.size


def test_each_pdf_page_is_drawn_as_a_png_at_the_page_width() -> None:
    pdf = image_bytes(595, 842, "PDF", pages=2)

    assert page_count(pdf, "application/pdf") == 2
    png = page_png(pdf, "application/pdf", 2)

    assert png.startswith(PNG_MAGIC)
    assert size_of(png)[0] == PAGE_WIDTH_PIXELS


@pytest.mark.parametrize("page_number", [0, 3])
def test_a_page_outside_the_document_is_refused(page_number: int) -> None:
    pdf = image_bytes(595, 842, "PDF", pages=2)
    with pytest.raises(NoSuchPage):
        page_png(pdf, "application/pdf", page_number)


def test_a_file_that_only_looks_like_a_pdf_has_no_page_to_show() -> None:
    fake_pdf = b"%PDF-1.7\nnot really a pdf"

    assert page_count(fake_pdf, "application/pdf") == 0
    with pytest.raises(NoSuchPage):
        page_png(fake_pdf, "application/pdf", 1)


def test_a_broken_image_has_no_page_to_show() -> None:
    with pytest.raises(NoSuchPage):
        page_png(PNG_MAGIC + b"truncated", "image/png", 1)


def test_a_very_tall_image_is_cut_off_rather_than_drawn_whole() -> None:
    tall = image_bytes(100, 100 * (MAX_PAGE_ASPECT + 5), "PNG")

    width, height = size_of(page_png(tall, "image/png", 1))

    assert (width, height) == (PAGE_WIDTH_PIXELS, PAGE_WIDTH_PIXELS * MAX_PAGE_ASPECT)


def test_a_drafted_payout_names_its_pack_and_the_pack_serves_its_pages(
    session: Session, tmp_path: Path
) -> None:
    _, pack = stored_pack(session, case=1, seed=SCREEN_SEED, folder=tmp_path)
    draft_pack(session, pack.id)
    session.commit()
    client = signed_in_client(session, "screen-budi")

    pack_view = client.get(f"/v1/packs/{pack.id}").json()
    payout = client.get(f"/v1/payouts/{pack_view['payout_id']}").json()
    document = pack_view["documents"][0]
    pages_url = f"/v1/packs/{pack.id}/documents/{document['id']}/pages"
    page = client.get(f"{pages_url}/1")
    missing = client.get(f"{pages_url}/{document['pages'] + 1}")

    assert payout["pack_id"] == str(pack.id)
    assert document["pages"] >= 1
    assert page.headers["content-type"] == "image/png"
    assert page.content.startswith(PNG_MAGIC)
    assert missing.status_code == 404
    assert "has no page" in missing.json()["detail"]


def test_the_built_screen_is_served_with_its_security_headers(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<!doctype html><title>screen</title>")
    files = screen_files(tmp_path)
    assert files is not None
    app = FastAPI()
    app.mount("/", files)

    response = TestClient(app).get("/")

    assert response.status_code == 200
    assert "script-src 'self'" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"


def test_no_screen_is_served_before_it_is_built(tmp_path: Path) -> None:
    assert screen_files(tmp_path) is None
