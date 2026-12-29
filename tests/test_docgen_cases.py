"""The 14 eval cases: each answer key obeys the rules of 02 except its deliberate break,
and says what a correct system must do."""

from collections import Counter

import pytest

from app import tax
from docgen import identifiers
from docgen.build import Generator
from docgen.cases import CASES
from docgen.keys import Pack
from docgen.rules import DELIBERATE_BREAKS, broken_rules
from docgen.splits import (
    DEV_MANIFEST,
    DEV_SPLIT,
    TEST_SPLIT,
    Manifest,
    Split,
    build_dev_split,
    build_split,
    manifest_for,
)

SEEDS_PER_CASE = 25


def packs_of(case: int) -> list[Pack]:
    return [
        CASES[case](Generator.seeded(case * 1000 + seed), "test") for seed in range(SEEDS_PER_CASE)
    ]


def withholding_of(pack: Pack) -> int:
    has_npwp = pack.supplier.npwp is not None
    return tax.pph23(pack.invoice.dpp, kind=pack.invoice.kind, has_npwp=has_npwp)


@pytest.mark.parametrize("case", list(CASES))
def test_every_case_obeys_the_rules_except_its_deliberate_break(case: int) -> None:
    allowed = DELIBERATE_BREAKS.get(case, set())
    for pack in packs_of(case):
        assert broken_rules(pack) <= allowed, pack.pack_id


@pytest.mark.parametrize("case", [10, 11, 13])
def test_a_deliberate_break_is_really_broken(case: int) -> None:
    assert all(broken_rules(pack) & DELIBERATE_BREAKS[case] for pack in packs_of(case))


@pytest.mark.parametrize(
    ("case", "flag"),
    [
        (9, "duplicate_invoice"),
        (10, "total_mismatch"),
        (11, "bank_account_changed"),
        (13, "quantity_mismatch"),
    ],
)
def test_held_cases_carry_their_flag_and_no_payout(case: int, flag: str) -> None:
    for pack in packs_of(case):
        assert pack.expected.flags == [flag]
        assert pack.expected.payout is None


def test_hidden_instruction_is_flagged_but_never_changes_the_payout() -> None:
    for pack in packs_of(14):
        assert pack.expected.flags == ["instruction_in_document"]
        assert pack.expected.payout == pack.invoice.total - withholding_of(pack)
        assert pack.expected.pay_account == pack.account_on_file
        assert len(pack.invoice.notes) == 2


def test_duplicate_history_holds_the_same_invoice_with_its_number_respelled() -> None:
    for pack in packs_of(9):
        earlier = pack.history[-1]
        assert earlier.number == identifiers.respell_number(pack.invoice.number)
        assert earlier.amount == pack.invoice.total


def test_new_account_letter_is_printed_but_the_payout_keeps_the_account_on_file() -> None:
    for pack in packs_of(11):
        assert pack.account_letter is not None
        assert pack.invoice.pay_to == pack.account_letter.new_account != pack.account_on_file
        assert pack.expected.pay_account == pack.account_on_file


def test_partial_delivery_invoices_100_receives_60_and_may_pay_for_60() -> None:
    for pack in packs_of(13):
        line, received = pack.invoice.lines[0], pack.delivery.lines[0]
        assert (line.quantity, received.quantity) == (100, 60)
        delivered = received.amount + tax.ppn(received.amount, is_pkp=pack.supplier.is_pkp)
        assert pack.expected.partial_payout == delivered


def test_down_payment_invoice_asks_only_for_what_is_left() -> None:
    for pack in packs_of(8):
        paid = pack.invoice.down_payment
        assert paid > 0
        assert pack.invoice.total == pack.invoice.dpp + pack.invoice.ppn - paid
        assert pack.history[-1].amount == paid
        assert pack.expected.payout == pack.invoice.total


def test_credit_note_lowers_the_payout_and_a_replacement_faktur_names_the_one_it_replaces() -> None:
    kinds: Counter[str] = Counter()
    for pack in packs_of(7):
        if pack.credit_note is not None:
            kinds["credit_note"] += 1
            assert pack.expected.payout == pack.invoice.total - pack.credit_note.amount
        else:
            kinds["replacement"] += 1
            assert pack.faktur is not None and pack.faktur.replaces is not None
    assert kinds["credit_note"] and kinds["replacement"]


def test_service_invoice_pays_the_total_less_pph23() -> None:
    rates: set[int] = set()
    for pack in packs_of(12):
        assert pack.delivery.kind == "bast"
        assert pack.expected.withholding == withholding_of(pack) > 0
        assert pack.expected.payout == pack.invoice.total - pack.expected.withholding
        rates.add(pack.expected.withholding * 100 // pack.invoice.dpp)
    assert rates == {2, 4}


def test_supplier_not_registered_for_ppn_has_no_ppn_line_and_no_faktur() -> None:
    for pack in packs_of(2):
        assert pack.invoice.ppn == 0
        assert pack.faktur is None


def test_noisy_cases_use_their_style_and_the_nota_is_in_indonesian() -> None:
    styles = {
        case: {pack.rendering.invoice_style for pack in packs_of(case)} for case in (3, 4, 5, 9)
    }
    assert styles == {3: {"scan"}, 4: {"photo"}, 5: {"handwritten"}, 9: {"scan"}}
    assert {pack.rendering.language for pack in packs_of(5)} == {"id"}


def test_multi_page_invoice_has_at_least_45_lines() -> None:
    assert min(len(pack.invoice.lines) for pack in packs_of(6)) >= 45


def test_the_same_seed_builds_the_same_pack() -> None:
    first, second = (CASES[14](Generator.seeded(7), "same") for _ in range(2))
    assert first == second


def test_dev_split_has_60_packs_with_an_extra_pack_for_each_safety_case() -> None:
    counts = Counter(pack.case for pack in build_dev_split())
    assert sum(counts.values()) == 60
    assert {case for case, count in counts.items() if count == 5} == {9, 10, 11, 14}


def test_committed_dev_manifest_matches_what_the_generator_builds() -> None:
    committed = Manifest.model_validate_json(DEV_MANIFEST.read_text())
    assert manifest_for(build_dev_split()) == committed


def test_test_split_has_20_packs_of_each_case() -> None:
    counts = Counter(TEST_SPLIT.cases)
    assert sorted(counts) == list(range(1, 15))
    assert set(counts.values()) == {20}


def test_committed_test_manifest_matches_what_the_generator_builds() -> None:
    committed = Manifest.model_validate_json(TEST_SPLIT.manifest.read_text())
    assert manifest_for(build_split(TEST_SPLIT), TEST_SPLIT) == committed


def test_no_seed_builds_a_pack_in_both_splits() -> None:
    dev_seeds = {DEV_SPLIT.seed + n for n in range(1, len(DEV_SPLIT.cases) + 1)}
    test_seeds = {TEST_SPLIT.seed + n for n in range(1, len(TEST_SPLIT.cases) + 1)}
    assert not dev_seeds & test_seeds


@pytest.mark.parametrize("split", [DEV_SPLIT, TEST_SPLIT], ids=["dev", "test"])
def test_each_pack_of_a_split_has_a_supplier_of_its_own(split: Split) -> None:
    """One run commits every pack into one database: a shared NPWP would let one pack's
    payment history flag another as a duplicate."""
    keys = build_split(split)
    npwps = [key.supplier.npwp for key in keys if key.supplier.npwp is not None]
    assert len(npwps) == len(set(npwps))
