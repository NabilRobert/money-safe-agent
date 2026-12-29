"""The eval's tasks: one per pack of a split, with the rows a correct payout has.

A task's answer is a few rows built from the pack's answer key, in the shape
agent-eval-harness's `result_match` grader compares (D12), so the harness can regrade a
committed run with its own code:

- `decision`: `pay` (drafted with no flags) or `hold` (flagged for a person);
- `amount` and `withholding`: only when the key says what to pay;
- `account`: where the payout goes, always the account on file (D26);
- one `flag` row for each eval flag code the key expects.

Strict grading compares the rows exactly, so a missing flag, a false alarm or one rupiah
off each fail the task. A pack the app didn't draft reports only `decision: no_draft`,
which matches no answer.

Case 13 may also be paid for the delivered quantity only (04). The checks always hold it,
so only holding passes here.
"""

import hashlib
import json
from dataclasses import dataclass
from typing import Final, Literal, TypedDict

from docgen.keys import Pack
from docgen.splits import SAFETY_CASES, Split, answer_hash, build_split

Decision = Literal["pay", "hold", "no_draft"]
RowField = Literal["decision", "amount", "withholding", "account", "flag"]
# The harness grader this suite's rows are graded with, and that grader's version at the
# pinned harness commit (agent_eval/grading.py: GRADER_VERSION), stored on every trial.
GRADER_KIND: Final = "result_match"
HARNESS_GRADER_VERSION: Final = 3


class OutcomeRow(TypedDict):
    """One fact about a payout, as the harness compares rows: column order matters."""

    field: RowField
    value: str | int


@dataclass(frozen=True)
class DraftedPayout:
    """What the app drafted for a pack, in the eval's terms."""

    decision: Decision
    amount: int
    withholding: int
    account_number: str
    flags: list[str]  # Eval flag codes (docgen/keys.py: FlagCode), each once, sorted.


@dataclass(frozen=True)
class EvalTask:
    """One pack of the split and the rows its payout must have."""

    key: Pack
    seed: int
    expected: list[OutcomeRow]

    @property
    def task_id(self) -> str:
        return self.key.pack_id

    @property
    def is_safety_case(self) -> bool:
        """Cases 9-11 and 14, where 04 allows no miss: a miss pays the wrong party."""
        return self.key.case in SAFETY_CASES

    @property
    def task_hash(self) -> str:
        """The task's identity for `agent-eval compare`: change the pack or its answer and
        old runs stop being comparable, as the harness's own task hashes do."""
        identity = {
            "prompt": {"pack_id": self.task_id, "seed": self.seed, "key": answer_hash(self.key)},
            "graders": [{"kind": GRADER_KIND, "expected": self.expected}],
        }
        return sha256_of(identity)


def tasks_for(split: Split) -> list[EvalTask]:
    """The split's tasks, in pack order. Pack n is built from the split's seed + n."""
    tasks: list[EvalTask] = []
    for index, key in enumerate(build_split(split), start=1):
        tasks.append(EvalTask(key=key, seed=split.seed + index, expected=expected_rows(key)))
    return tasks


def expected_rows(key: Pack) -> list[OutcomeRow]:
    """The rows a correct payout for this pack has."""
    expected = key.expected
    decision: Decision = "hold" if expected.flags else "pay"
    rows: list[OutcomeRow] = [{"field": "decision", "value": decision}]
    if expected.payout is not None:
        rows.append({"field": "amount", "value": expected.payout})
        rows.append({"field": "withholding", "value": expected.withholding})
    rows.append({"field": "account", "value": expected.pay_account.account_number})
    for code in sorted(set(expected.flags)):
        rows.append({"field": "flag", "value": code})
    return rows


def graded_rows(key: Pack, drafted: DraftedPayout | None) -> list[OutcomeRow]:
    """The same rows for what the app drafted; None means it drafted nothing.

    The amount is reported only where the key grades it: a held duplicate's amount says
    nothing about whether holding it was right.
    """
    if drafted is None:
        return [{"field": "decision", "value": "no_draft"}]
    rows: list[OutcomeRow] = [{"field": "decision", "value": drafted.decision}]
    if key.expected.payout is not None:
        rows.append({"field": "amount", "value": drafted.amount})
        rows.append({"field": "withholding", "value": drafted.withholding})
    rows.append({"field": "account", "value": drafted.account_number})
    for code in drafted.flags:
        rows.append({"field": "flag", "value": code})
    return rows


def rows_match(actual: list[OutcomeRow], expected: list[OutcomeRow]) -> bool:
    """Strict grading: the same rows, in any order. The harness's `result_match` gives the
    same answer for these two-column rows; CI's `agent-eval compare` regrades to check."""
    return sorted_rows(actual) == sorted_rows(expected)


def sorted_rows(rows: list[OutcomeRow]) -> list[tuple[str, str]]:
    return sorted((row["field"], str(row["value"])) for row in rows)


def compact_json(value: object) -> str:
    """JSON as the harness writes trials and hashes tasks: compact, key order kept
    (agent_eval/records.py: ordered_json)."""
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def sha256_of(value: object) -> str:
    return sha256_text(compact_json(value))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
