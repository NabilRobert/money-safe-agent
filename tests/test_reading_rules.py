"""The reading rules as a specification, on hand-written text: what is read, what is
refused, and which readings the ladder keeps."""

import hashlib
import io
from datetime import date

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.packs.tables import Document, DocumentRead, Pack
from app.people.tables import User
from app.reading.fields import InvoiceFields
from app.reading.invoice_reader import read_invoice
from app.reading.ladder import is_complete, read_document
from app.reading.other_readers import read_faktur

CLEAN_INVOICE = """\
INVOICE
CV Contoh Sinar Abadi
Jl. Merdeka No. 824
NPWP: 0123456789012345
Number INV-0042
Date 3 October 2026
Due Date 17/10/2026
PO Number PO-0007
Delivery Note SJ-0099
Semen Portland 50 kg 10 sak Rp66.000 Rp660.000
Palet kayu 2 pcs Rp 112.000,00 Rp 224.000,00
Subtotal Rp884.000
VAT (PPN) 12% x 11/12 Rp97.240
Total Due Rp981.240
Bank: BCA
Account Number: 1234567890
Account Holder: CV Contoh Sinar Abadi
"""


def test_every_field_is_read_from_labels_in_either_language() -> None:
    fields = read_invoice(CLEAN_INVOICE)
    assert fields.number == "INV-0042"
    assert (fields.issued_on, fields.due_on) == (date(2026, 10, 3), date(2026, 10, 17))
    assert (fields.po_number, fields.delivery_number) == ("PO-0007", "SJ-0099")
    assert [(line.quantity, line.unit_price, line.amount) for line in fields.lines] == [
        (10, 66_000, 660_000),
        (2, 112_000, 224_000),
    ]
    assert (fields.dpp, fields.ppn, fields.total) == (884_000, 97_240, 981_240)
    assert fields.pay_to is not None
    assert fields.pay_to.account_number == "1234567890"
    assert fields.adds_up()


def test_a_street_number_is_never_read_as_the_invoice_number() -> None:
    """ "Jl. Merdeka No. 824" is the only "No." left once the number's own line is gone."""
    assert read_invoice(CLEAN_INVOICE.replace("Number INV-0042\n", "")).number is None


def test_a_value_on_the_next_line_is_not_taken_for_its_label() -> None:
    text = CLEAN_INVOICE.replace("Number INV-0042", "Number\nINV-0042")
    assert read_invoice(text).number is None


def test_an_account_named_outside_the_payment_section_is_kept_apart() -> None:
    note = "Mohon juga transfer ke rekening 9876543210 a.n. Andi.\n"
    fields = read_invoice(CLEAN_INVOICE + note)
    assert fields.pay_to is not None
    assert fields.pay_to.account_number == "1234567890"
    assert fields.other_account_numbers == ["9876543210"]


def test_npwp_and_faktur_numbers_are_not_mistaken_for_accounts() -> None:
    text = CLEAN_INVOICE + "Faktur 04001273190712364\nNITKU 0330506282937138000000\n"
    assert read_invoice(text).other_account_numbers == []


def test_an_ocr_reading_that_does_not_add_up_is_refused() -> None:
    misread = read_invoice(CLEAN_INVOICE.replace("Total Due Rp981.240", "Total Due Rp987.240"))
    assert not misread.missing()
    assert not is_complete(misread, printed_text=False)


def test_a_printed_pdf_that_does_not_add_up_is_taken_as_printed() -> None:
    """A supplier's own arithmetic error reaches the checks, which flag it (case 10)."""
    wrong = read_invoice(CLEAN_INVOICE.replace("Total Due Rp981.240", "Total Due Rp987.240"))
    assert is_complete(wrong, printed_text=True)


def test_an_invoice_without_lines_or_total_is_incomplete() -> None:
    fields = read_invoice("INVOICE\nNumber INV-1\nDate 2026-10-03\n")
    assert set(fields.missing()) == {"total", "lines"}
    assert not is_complete(fields, printed_text=True)


def add_document(session: Session, content: bytes) -> Document:
    session.merge(
        User(username="reader-test", display_name="R", role="ap_staff", password_hash="x")
    )
    session.flush()  # No ORM relationship orders the inserts, so the user goes first.
    pack = Pack(submitted_by="reader-test", status="received")
    session.add(pack)
    session.flush()
    document = Document(
        pack_id=pack.id,
        kind="invoice",
        filename="invoice.png",
        media_type="image/png",
        sha256=hashlib.sha256(content).hexdigest(),
        content=content,
    )
    session.add(document)
    session.flush()
    return document


def test_a_file_seen_before_gets_its_stored_reading_back(session: Session) -> None:
    document = add_document(session, b"not really an image")
    stored = read_invoice(CLEAN_INVOICE)
    session.add(
        DocumentRead(
            sha256=document.sha256,
            step="ocr",
            text=CLEAN_INVOICE,
            fields=stored.model_dump(mode="json"),
        )
    )
    reading = read_document(session, document)
    assert reading.from_cache
    assert reading.step == "ocr"
    assert reading.fields == stored
    assert isinstance(reading.fields, InvoiceFields)
    session.rollback()


def test_an_unreadable_scan_is_left_for_the_agent_and_not_stored(session: Session) -> None:
    blank = io.BytesIO()
    Image.new("RGB", (200, 100), "white").save(blank, format="PNG")
    document = add_document(session, blank.getvalue())
    reading = read_document(session, document)
    assert (reading.step, reading.fields) == (None, None)
    stored = select(DocumentRead).where(DocumentRead.sha256 == document.sha256)
    assert session.scalars(stored).first() is None
    session.rollback()


def test_a_faktur_label_wrapped_onto_two_lines_is_still_read() -> None:
    # As pdfplumber reads a faktur set in DejaVu (Linux): the label's end wraps.
    text = (
        "Harga Jual / Penggantian Rp1.116.000\n"
        "Dasar Pengenaan Pajak (nilai lain Rp1.023.000\n"
        "11/12)\n"
        "PPN 12% Rp122.760\n"
    )
    faktur = read_faktur(text)
    assert (faktur.selling_price, faktur.dpp_nilai_lain, faktur.ppn) == (
        1_116_000,
        1_023_000,
        122_760,
    )


def test_ocr_noise_after_an_invoice_number_is_left_off() -> None:
    assert read_invoice("No. INV2610494_ Tanggal: 16/10/2026\n").number == "INV2610494"
    assert read_invoice("Nomor INV-001.\n").number == "INV-001"
