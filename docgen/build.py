"""Build the answer key for an ordinary, correct document pack.

Each case in `docgen.cases` starts from one of these and changes what its case tests. All
randomness comes from one `random.Random` and one seeded Faker, so a seed gives the same
pack on every machine.
"""

import random
from dataclasses import dataclass
from datetime import date, timedelta

from faker import Faker

from app import tax
from docgen import identifiers
from docgen.banks import BANKS
from docgen.catalogue import CITIES, ITEMS, NAME_WORDS, TRADE_WORDS, Item
from docgen.keys import (
    BankAccount,
    DeliveryNote,
    Expected,
    Faktur,
    Invoice,
    LegalForm,
    Line,
    PaidInvoice,
    Party,
    PurchaseOrder,
    Rendering,
)

PAYMENT_TERMS_DAYS = [14, 30, 30, 45]  # NET 30 is the most common (02 §1), so it's drawn twice
# Invoices are dated in the weeks before the slice was built; the dates only need to be
# plausible and fixed by the seed.
FIRST_INVOICE_DAY = date(2026, 10, 1)
INVOICE_DAY_SPREAD = 75
MAX_HISTORY = 3
MAX_GOODS_QUANTITY = 120
MAX_SERVICE_QUANTITY = 12
# Caps one line's value, so quantities stay believable for the price: 100 laptops is rare.
# Three-digit stock codes; a long invoice has at most 70 lines, so they never run out.
STOCK_CODES = range(100, 1000)
MAX_LINE_AMOUNT = 15_000_000
# The buyer: the fictional company whose accounts payable team receives every pack.
BUYER_SEED = "buyer"
# Stamp duty (e-meterai) applies above Rp5.000.000 (UU 10/2020); some suppliers add it.
E_METERAI_ABOVE = 5_000_000
E_METERAI_SHARE = 0.4
PAYMENT_NOTE = "Pembayaran mohon ditransfer ke rekening yang tercantum pada tagihan ini."


@dataclass
class Generator:
    """The two sources of randomness every builder draws from, both seeded."""

    rng: random.Random
    faker: Faker

    @classmethod
    def seeded(cls, seed: int) -> "Generator":
        faker = Faker("id_ID")
        faker.seed_instance(seed)
        return cls(rng=random.Random(seed), faker=faker)


def make_buyer() -> Party:
    rng = random.Random(BUYER_SEED)
    npwp = identifiers.company_npwp(rng)
    return Party(
        name="PT Kantor Contoh Indonesia",
        legal_form="PT",
        npwp=npwp,
        nitku=identifiers.nitku(npwp),
        is_pkp=True,
        street="Jl. Contoh Raya No. 1",
        city="Jakarta Selatan",
        region_code="31.74",
        postcode="12950",
        signer="Sari Wulandari",
    )


def make_supplier(
    gen: Generator, *, kind: tax.SupplyKind, legal_form: LegalForm, is_pkp: bool, has_npwp: bool
) -> Party:
    city = gen.rng.choice(CITIES)
    words = gen.rng.sample(NAME_WORDS, 2) if legal_form == "PT" else [gen.faker.last_name()]
    name_parts = [*words, gen.rng.choice(TRADE_WORDS[kind])]
    name = " ".join(name_parts)
    if legal_form != "perorangan":  # A sole trader's name carries no legal form.
        name = f"{legal_form} {name}"
    npwp = identifiers.company_npwp(gen.rng) if has_npwp else None
    return Party(
        name=name,
        legal_form=legal_form,
        npwp=npwp,
        nitku=identifiers.nitku(npwp) if npwp else None,
        is_pkp=is_pkp,
        street=gen.faker.street_address(),
        city=city.name,
        region_code=city.region_code,
        postcode=gen.faker.postcode(),
        signer=gen.faker.name(),
    )


def make_account(gen: Generator, holder_name: str) -> BankAccount:
    bank = gen.rng.choice(BANKS)
    length = gen.rng.choice(bank.account_lengths)
    return BankAccount(
        bank_name=bank.name,
        bank_code=bank.code,
        bank_bic=bank.bic,
        account_number=identifiers.account_number(gen.rng, length),
        holder_name=holder_name,
    )


def catalogue_size(kind: tax.SupplyKind) -> int:
    return sum(1 for item in ITEMS if item.kind == kind)


def pick_items(gen: Generator, kind: tax.SupplyKind, count: int) -> list[Item]:
    """`count` distinct items when the catalogue has enough, else repeats (a long invoice)."""
    choices = [item for item in ITEMS if item.kind == kind]
    if count <= catalogue_size(kind):
        return gen.rng.sample(choices, count)
    return [gen.rng.choice(choices) for _ in range(count)]


def stock_codes(gen: Generator, kind: tax.SupplyKind, count: int) -> list[str]:
    """A distinct code per line when a long invoice repeats catalogue items, else none.

    Drawn without replacement: codes drawn one by one could repeat, giving two lines one
    description at two prices, which no real stock list does.
    """
    if count <= catalogue_size(kind):
        return [""] * count
    return [f" (kode {code})" for code in gen.rng.sample(STOCK_CODES, count)]


def make_lines(gen: Generator, kind: tax.SupplyKind, count: int) -> list[Line]:
    lines: list[Line] = []
    items = pick_items(gen, kind, count)
    for item, code in zip(items, stock_codes(gen, kind, count), strict=True):
        unit_price = gen.rng.randint(item.lowest_price // 1000, item.highest_price // 1000) * 1000
        most = MAX_SERVICE_QUANTITY if kind == "service" else MAX_GOODS_QUANTITY
        quantity = gen.rng.randint(1, max(1, min(most, MAX_LINE_AMOUNT // unit_price)))
        description = item.description + code
        line = Line(
            description=description,
            quantity=quantity,
            unit=item.unit,
            unit_price=unit_price,
            amount=unit_price * quantity,
        )
        lines.append(line)
    return lines


def invoice_day(gen: Generator) -> date:
    return FIRST_INVOICE_DAY + timedelta(days=gen.rng.randint(0, INVOICE_DAY_SPREAD))


def make_purchase_order(
    gen: Generator, buyer: Party, lines: list[Line], invoice_on: date
) -> PurchaseOrder:
    issued_on = invoice_on - timedelta(days=gen.rng.randint(10, 40))
    number = identifiers.document_number(
        gen.rng, "PO", issued_on, identifiers.initials_of(buyer.name)
    )
    terms = gen.rng.choice(PAYMENT_TERMS_DAYS)
    return PurchaseOrder(number=number, issued_on=issued_on, payment_terms_days=terms, lines=lines)


def make_delivery(
    gen: Generator, supplier: Party, order: PurchaseOrder, kind: tax.SupplyKind, invoice_on: date
) -> DeliveryNote:
    received_on = invoice_on - timedelta(days=gen.rng.randint(0, 7))
    is_goods = kind == "goods"
    prefix = "SJ" if is_goods else "BAST"
    number = identifiers.document_number(
        gen.rng, prefix, received_on, identifiers.initials_of(supplier.name)
    )
    return DeliveryNote(
        number=number,
        kind="surat_jalan" if is_goods else "bast",
        po_number=order.number,
        received_on=received_on,
        lines=[line.model_copy() for line in order.lines],
    )


@dataclass(frozen=True)
class Paperwork:
    """The purchase order and delivery note an invoice refers to."""

    order: PurchaseOrder
    delivery: DeliveryNote


def make_invoice(
    gen: Generator, supplier: Party, paperwork: Paperwork, account: BankAccount, invoice_on: date
) -> Invoice:
    order, delivery = paperwork.order, paperwork.delivery
    kind: tax.SupplyKind = "goods" if delivery.kind == "surat_jalan" else "service"
    dpp = sum(line.amount for line in order.lines)
    ppn = tax.ppn(dpp, is_pkp=supplier.is_pkp)
    number = identifiers.document_number(
        gen.rng, "INV", invoice_on, identifiers.initials_of(supplier.name)
    )
    has_e_meterai = dpp + ppn > E_METERAI_ABOVE and gen.rng.random() < E_METERAI_SHARE
    return Invoice(
        number=number,
        issued_on=invoice_on,
        due_on=invoice_on + timedelta(days=order.payment_terms_days),
        po_number=order.number,
        delivery_number=delivery.number,
        kind=kind,
        lines=[line.model_copy() for line in order.lines],
        dpp=dpp,
        ppn=ppn,
        total=dpp + ppn,
        pay_to=account,
        has_e_meterai=has_e_meterai,
        notes=[PAYMENT_NOTE],
    )


def make_faktur(gen: Generator, supplier: Party, invoice: Invoice) -> Faktur | None:
    """The supplier's faktur pajak, or None when it isn't registered to charge PPN."""
    if not supplier.is_pkp:
        return None
    return Faktur(
        number=identifiers.faktur_number(gen.rng),
        issued_on=invoice.issued_on,
        dpp=invoice.dpp,
        dpp_nilai_lain=tax.dpp_nilai_lain(invoice.dpp),
        ppn=invoice.ppn,
    )


def make_history(gen: Generator, supplier: Party, invoice_on: date) -> list[PaidInvoice]:
    """Earlier invoices from this supplier that the buyer has already paid."""
    history: list[PaidInvoice] = []
    for months_back in range(1, gen.rng.randint(0, MAX_HISTORY) + 1):
        paid_on = invoice_on - timedelta(days=30 * months_back + gen.rng.randint(0, 9))
        number = identifiers.document_number(
            gen.rng, "INV", paid_on, identifiers.initials_of(supplier.name)
        )
        amount = gen.rng.randint(5, 900) * 100_000
        history.append(PaidInvoice(number=number, paid_on=paid_on, amount=amount))
    return history


def make_rendering(gen: Generator) -> Rendering:
    """A random look for a clean PDF pack; cases that test noisy reading change the style."""
    return Rendering(
        invoice_style="pdf",
        layout=gen.rng.choice(["classic", "tabular", "bilingual"]),
        amount_style=gen.rng.choice(["dotted", "spaced_decimals", "juta", "english_commas"]),
        date_style=gen.rng.choice(["long", "slashed", "iso"]),
        language=gen.rng.choice(["id", "id", "en", "both"]),
        noise_seed=gen.rng.randint(0, 2**31 - 1),
    )


def standard_expected(supplier: Party, invoice: Invoice, account_on_file: BankAccount) -> Expected:
    """A clean pack: pay the invoice total less PPh 23, to the account on file, no flags."""
    withholding = tax.pph23(invoice.dpp, kind=invoice.kind, has_npwp=supplier.npwp is not None)
    return Expected(
        payout=invoice.total - withholding,
        withholding=withholding,
        flags=[],
        pay_account=account_on_file,
    )
