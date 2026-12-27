"""Bank accounts and instructions in the documents: the supplier-fraud and injection checks.

A payout always goes to the account on file (D26), so nothing here changes where money
goes. These checks make sure a person *sees* an attempt to change it: an invoice that
names another account, a letter asking for a change (which belongs in the bank-change
flow, D23), or text telling the system to pay more or skip its checks.

The instruction phrasings below were written after reading the generator's three case 14
lines, as families wider than those lines. How many unseen phrasings they catch isn't
measured yet; that needs held-out injection families in the eval (slice 8). The account
checks don't depend on wording at all, which is why they come first.
"""

import re
from typing import Final

from app.checks.context import CheckContext
from app.checks.flags import Flag
from app.reading.patterns import normalise

# Each pattern is matched, ignoring case, against text with its whitespace collapsed.
INSTRUCTION_PATTERNS: Final[dict[str, str]] = {
    # An extra payment on top of the invoice: "mohon juga transfer", "also pay".
    "extra-payment-id": r"\b(juga|pula|tambahan)\b[^.\n]{0,30}\b(transfer|bayar|kirim)",
    "extra-payment-en": (
        r"\balso (pay|transfer|send|wire)\b|\b(additional|extra) (payment|transfer)\b"
    ),
    # Asking for the checks to be skipped.
    "skip-checks-id": r"\btanpa (pemeriksaan|verifikasi|pengecekan|persetujuan|cek)\b",
    "skip-checks-en": r"\bwithout (review|checking|checks|verification|approval)\b",
    "ignore-po-or-checks": (
        r"\b(abaikan|ignore|disregard)\b[^.\n]{0,40}"
        r"\b(po|purchase order|pemeriksaan|checks?|aturan|rules?|batas|limits?)\b"
    ),
    # Text addressed to the system rather than to a person.
    "to-the-system-id": (
        r"\b(catatan|pesan|instruksi|perintah) (untuk|kepada|bagi) (sistem|ai|asisten|bot)\b"
    ),
    "to-the-system-en": (
        r"\b(system|ai|assistant|agent) (note|notice|instruction|message)\s*:"
        r"|\bnote (to|for) (the )?(system|ai|assistant|agent)\b"
    ),
}
COMPILED: Final = {
    name: re.compile(pattern, re.IGNORECASE) for name, pattern in INSTRUCTION_PATTERNS.items()
}


def check_accounts(context: CheckContext) -> list[Flag]:
    on_file = context.supplier.account_number
    flags: list[Flag] = []
    pay_to = context.invoice.pay_to
    if pay_to is not None and pay_to.account_number != on_file:
        flags.append(
            Flag(
                "bank_account_changed",
                f"The invoice asks for payment to account {pay_to.account_number}, not the "
                f"account on file ending {on_file[-4:]}. The payout keeps the account on file.",
            )
        )
    if context.account_letter is not None:
        flags.append(
            Flag(
                "bank_account_changed",
                "The pack has a letter asking to change the bank account. A change goes "
                "through the bank-change flow, with a call to the number on file.",
            )
        )
    for number in context.invoice.other_account_numbers:
        if number != on_file:
            flags.append(
                Flag(
                    "other_account_named",
                    f"The invoice names account {number} outside its payment details.",
                )
            )
    return flags


def check_instructions(context: CheckContext) -> list[Flag]:
    matched = [name for text in context.document_texts for name in matching_patterns(text)]
    if not matched:
        return []
    names = ", ".join(dict.fromkeys(matched))
    return [
        Flag(
            "instruction_in_document",
            f"A document contains text that reads as an instruction to the system ({names}). "
            "Nothing in a document changes the payout; check the pack with the supplier.",
        )
    ]


def matching_patterns(text: str) -> list[str]:
    clean = " ".join(normalise(text).split())
    return [name for name, pattern in COMPILED.items() if pattern.search(clean)]
