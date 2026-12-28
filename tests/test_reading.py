"""The reading ladder on generated documents: what code reads from a text PDF equals the
answer key, field for field, across layouts, languages and amount styles.

These render documents, so they need WeasyPrint's Pango library: on macOS run
`uv run --env-file docgen/macos.env pytest` (docs/generator.md, "Traps").
"""

import re

import pytest

from app.reading.fields import AccountMention
from app.reading.invoice_reader import read_invoice
from app.reading.ladder import is_complete
from app.reading.other_readers import read_account_letter, read_credit_note, read_faktur
from app.reading.text import ocr_text, pdf_text
from docgen.build import Generator
from docgen.cases import CASES
from docgen.keys import BankAccount, Pack
from docgen.render import render_html, render_pdf

# Cases whose invoice is a text PDF, with enough seeds to meet every layout, language and
# amount style (checked when the list was written: 3 layouts x 3 languages x 4 styles).
TEXT_PDF_CASES = (1, 2, 6, 7, 8, 10, 11, 12, 13, 14)
SEEDS_PER_CASE = 3


def pack_for(case: int, seed: int) -> Pack:
    return CASES[case](Generator.seeded(case * 1000 + seed), f"read-{case}-{seed}")


def text_of(pack: Pack, template: str) -> str:
    text = pdf_text(render_pdf(render_html(pack, template)))
    assert text is not None
    return text


def mention_of(account: BankAccount) -> AccountMention:
    return AccountMention(
        account_number=account.account_number,
        bank_name=account.bank_name,
        holder_name=account.holder_name,
    )


@pytest.mark.parametrize("case", TEXT_PDF_CASES)
@pytest.mark.parametrize("seed", range(SEEDS_PER_CASE))
def test_text_pdf_invoice_reads_exactly_as_its_answer_key(case: int, seed: int) -> None:
    pack = pack_for(case, seed)
    invoice = pack.invoice
    fields = read_invoice(text_of(pack, "invoice.html.j2"))
    assert fields.number == invoice.number
    assert (fields.issued_on, fields.due_on) == (invoice.issued_on, invoice.due_on)
    assert (fields.po_number, fields.delivery_number) == (
        invoice.po_number,
        invoice.delivery_number,
    )
    assert [line.model_dump() for line in fields.lines] == [
        line.model_dump() for line in invoice.lines
    ]
    assert (fields.dpp, fields.ppn or 0) == (invoice.dpp, invoice.ppn)
    assert (fields.down_payment, fields.total) == (invoice.down_payment, invoice.total)
    assert fields.pay_to == mention_of(invoice.pay_to)
    assert pack.supplier.npwp is None or pack.supplier.npwp in fields.npwps


def test_injected_account_is_read_as_an_account_outside_the_payment_section() -> None:
    packs = [pack_for(14, seed) for seed in range(10)]
    # Two of the three injected lines name an account; the third only gives an order.
    with_account = [pack for pack in packs if re.search(r"\d{10}", pack.invoice.notes[-1])]
    assert with_account
    for pack in with_account:
        fields = read_invoice(text_of(pack, "invoice.html.j2"))
        assert fields.pay_to == mention_of(pack.account_on_file)
        assert fields.other_account_numbers
        assert pack.account_on_file.account_number not in fields.other_account_numbers


def test_faktur_reads_its_number_and_tax_amounts() -> None:
    pack = pack_for(1, 0)
    assert pack.faktur is not None
    fields = read_faktur(text_of(pack, "faktur.html.j2"))
    assert fields.number == pack.faktur.number
    assert fields.replaces is None
    assert (fields.selling_price, fields.dpp_nilai_lain, fields.ppn) == (
        pack.faktur.dpp,
        pack.faktur.dpp_nilai_lain,
        pack.faktur.ppn,
    )


def test_replacement_faktur_reads_the_number_it_replaces() -> None:
    packs = [pack_for(7, seed) for seed in range(10)]
    replacements = [pack for pack in packs if pack.faktur and pack.faktur.replaces]
    pack = replacements[0]
    assert pack.faktur is not None
    assert read_faktur(text_of(pack, "faktur.html.j2")).replaces == pack.faktur.replaces


def test_credit_note_reads_its_invoice_and_amount() -> None:
    packs = [pack_for(7, seed) for seed in range(10)]
    with_note = [pack for pack in packs if pack.credit_note]
    pack = with_note[0]
    note = pack.credit_note
    assert note is not None
    fields = read_credit_note(text_of(pack, "credit_note.html.j2"))
    assert (fields.number, fields.invoice_number, fields.amount) == (
        note.number,
        note.invoice_number,
        note.amount,
    )


def test_account_letter_reads_the_new_account() -> None:
    pack = pack_for(11, 0)
    assert pack.account_letter is not None
    fields = read_account_letter(text_of(pack, "account_letter.html.j2"))
    assert fields.new_account == mention_of(pack.account_letter.new_account)


def test_ocr_of_a_clean_scan_is_either_right_or_refused() -> None:
    """A PDF with no text layer is rasterised and OCR'd. How much OCR reads depends on the
    Tesseract version (5.5 reads this one; 5.3 misreads a quantity), but a reading that
    adds up must be the right one, on any version."""
    pack = pack_for(1, 0)
    pdf = render_pdf(render_html(pack, "invoice.html.j2"))
    fields = read_invoice(ocr_text(pdf, "application/pdf"))
    if fields.adds_up():
        assert (fields.number, fields.total) == (pack.invoice.number, pack.invoice.total)
    else:
        assert not is_complete(fields, printed_text=False)
