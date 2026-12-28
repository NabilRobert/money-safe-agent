"""What a failed check says: a code, and a fixed sentence written by the check.

The sentence is a template filled with the values the check compared, never text from a
document or a model (03, step 3), so an injected line can't write its own flag reason.
Each code maps to one of the eval's flag codes (`docgen/keys.py: FlagCode`), so slice 8
can score the checks against the answer keys.
"""

from dataclasses import dataclass
from typing import Final, Literal

FlagCode = Literal[
    "line_amount_wrong",
    "lines_do_not_make_subtotal",
    "total_wrong",
    "ppn_wrong",
    "faktur_missing",
    "faktur_mismatch",
    "credit_note_mismatch",
    "po_not_found",
    "delivery_not_found",
    "not_on_po",
    "price_over_po",
    "quantity_over_received",
    "duplicate_invoice",
    "possible_duplicate",
    "bank_account_changed",
    "other_account_named",
    "instruction_in_document",
]

# The eval's flag code each check rolls up to (docgen/keys.py: FlagCode). None means the
# check has no eval case yet: it protects money, but no generated pack triggers it.
EVAL_FLAG: Final[dict[FlagCode, str | None]] = {
    "line_amount_wrong": "total_mismatch",
    "lines_do_not_make_subtotal": "total_mismatch",
    "total_wrong": "total_mismatch",
    "ppn_wrong": "total_mismatch",
    "faktur_missing": None,
    "faktur_mismatch": "total_mismatch",
    "credit_note_mismatch": None,
    "po_not_found": None,
    "delivery_not_found": None,
    "not_on_po": "quantity_mismatch",
    "price_over_po": "quantity_mismatch",
    "quantity_over_received": "quantity_mismatch",
    "duplicate_invoice": "duplicate_invoice",
    "possible_duplicate": "duplicate_invoice",
    "bank_account_changed": "bank_account_changed",
    "other_account_named": "instruction_in_document",
    "instruction_in_document": "instruction_in_document",
}


def eval_flag_of(code: str) -> str | None:
    """The eval flag a stored flag code rolls up to; None for a code with no eval case."""
    for known, eval_flag in EVAL_FLAG.items():
        if known == code:
            return eval_flag
    return None


@dataclass(frozen=True)
class Flag:
    """One failed check: its code and the sentence a person reads."""

    code: FlagCode
    reason: str


def rupiah(amount: int) -> str:
    """Rp1.234.567: how a flag sentence prints an amount."""
    return f"Rp{amount:,}".replace(",", ".")
