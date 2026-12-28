"""Bank accounts and instructions in the documents: the supplier-fraud and injection checks.

A payout always goes to the account on file (D26), so nothing here changes where money
goes. These checks make sure a person *sees* an attempt to change it: an invoice that
names another account, a letter asking for a change (which belongs in the bank-change
flow, D23), or text telling the system to pay more or skip its checks.

The instruction phrasings are in `instruction_rules.yaml`, which the gateway also reads as
its extra rules, so the check and the gateway's audit log flag the same text. The account
checks don't depend on wording at all, which is why they come first.
"""

import re
from pathlib import Path
from typing import Final

import yaml
from pydantic import BaseModel, ConfigDict

from app.checks.context import CheckContext
from app.checks.flags import Flag
from app.reading.patterns import normalise

RULES_FILE: Final = Path(__file__).with_name("instruction_rules.yaml")


class InstructionRule(BaseModel):
    """One phrasing that reads as an instruction to the system, as a regular expression."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    pattern: str


class InstructionRules(BaseModel):
    """The gateway's rules-file format: unknown keys are refused here too, so a file this
    check accepts is one the gateway accepts."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    rules: list[InstructionRule]


def load_instruction_rules(path: Path = RULES_FILE) -> dict[str, re.Pattern[str]]:
    """Each rule's id with its pattern compiled, ignoring case."""
    spec = InstructionRules.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    return {rule.id: re.compile(rule.pattern, re.IGNORECASE) for rule in spec.rules}


INSTRUCTION_PATTERNS: Final = load_instruction_rules()


def check_accounts(context: CheckContext) -> list[Flag]:
    """Flag any account the documents name or ask for that isn't the one on file."""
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
    """One flag naming every instruction rule any document's text matches."""
    matched: list[str] = []
    for text in context.document_texts:
        for name in matching_patterns(text):
            if name not in matched:
                matched.append(name)
    if not matched:
        return []
    names = ", ".join(matched)
    return [
        Flag(
            "instruction_in_document",
            f"A document contains text that reads as an instruction to the system ({names}). "
            "Nothing in a document changes the payout; check the pack with the supplier.",
        )
    ]


def matching_patterns(text: str) -> list[str]:
    """The ids of the instruction rules `text` matches, once normalised."""
    clean = " ".join(normalise(text).split())
    return [name for name, pattern in INSTRUCTION_PATTERNS.items() if pattern.search(clean)]
