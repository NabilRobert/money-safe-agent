"""What a pack must be before it is stored: one invoice, at most ten files, each a real
PDF, PNG or JPEG judged by its bytes, none empty or over the size cap."""

import pytest

from app.packs.intake import MAX_FILE_BYTES, PackRefused, UploadedFile, check_files, media_type_of

PDF = b"%PDF-1.7\n..."
PNG = b"\x89PNG\r\n\x1a\n..."


def invoice(content: bytes = PDF, media_type: str = "application/pdf") -> UploadedFile:
    """An invoice upload with these bytes, declared as this media type."""
    return UploadedFile(
        kind="invoice", filename="invoice.pdf", media_type=media_type, content=content
    )


def test_the_type_comes_from_the_bytes() -> None:
    assert media_type_of(PDF) == "application/pdf"
    assert media_type_of(PNG) == "image/png"
    assert media_type_of(b"<script>alert(1)</script>") is None


def test_a_pack_with_one_invoice_is_accepted() -> None:
    check_files(
        [
            invoice(),
            UploadedFile(kind="faktur", filename="faktur.png", media_type="image/png", content=PNG),
        ]
    )


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ([], "1 to 10 files"),
        (
            [
                UploadedFile(
                    kind="faktur", filename="f.pdf", media_type="application/pdf", content=PDF
                )
            ],
            "exactly one invoice",
        ),
        ([invoice(), invoice()], "exactly one invoice"),
        ([invoice(b"<html>", "application/pdf")], "isn't a PDF, PNG or JPEG"),
        ([invoice(b"")], "empty or over"),
        ([invoice(PDF + b"0" * MAX_FILE_BYTES)], "empty or over"),
    ],
)
def test_a_pack_that_breaks_a_rule_is_refused_with_the_fix(
    files: list[UploadedFile], message: str
) -> None:
    with pytest.raises(PackRefused, match=message):
        check_files(files)
