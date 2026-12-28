"""The gate's own rule (04): no missed safety case, in a run made on the current suite.

`agent-eval compare` fails the build on a significant drop across the suite, but a single
missed duplicate is too small for any statistical test to see, and it is a payout to the
wrong party. So CI also runs `money-safe-eval check` on the latest run. It fails when:

- the run's tasks aren't the committed split's (the generator or the answers changed
  since the run was made, so it measures something else);
- a pack of the split has no trial;
- any safety-case pack (9-11, 14) was drafted without being caught: not held with every
  flag its answer has, or (case 14) the amount moved, or the account isn't the one on file.

04 calls a miss "a payout to the wrong party", and asks for 100% recall:
- An extra flag on a held pack isn't a miss. It still fails the trial in the suite's
  strict score. Case 9 is always a scan, and OCR noise can read some number as a second
  account (`other_account_named`), so this happens.
- A pack the app didn't draft isn't a miss either: with no payout there is nothing to pay.
  It waits for the agent or a person, and fails the trial in the suite's score. In a
  code-only run, most scanned duplicates end there.
"""

from collections import Counter
from pathlib import Path

from docgen.splits import Split
from evals.records import Trial, read_run
from evals.suite import EvalTask, OutcomeRow, sorted_rows, tasks_for


def problems_in(run_dir: Path, split: Split) -> list[str]:
    """Each reason the run fails the gate, in words; empty when it passes."""
    meta, trials = read_run(run_dir)
    tasks = {task.task_id: task for task in tasks_for(split)}
    stale = sorted(
        task_id
        for task_id, task_hash in meta.suite.task_hashes.items()
        if task_id not in tasks or tasks[task_id].task_hash != task_hash
    )
    if stale:
        return [
            f"{meta.run_id} was made on other packs or answers than the committed "
            f"{split.name} split ({len(stale)} differ, e.g. {stale[0]}): record a new run "
            "with `money-safe-eval run`."
        ]
    problems: list[str] = []
    missing = sorted(set(tasks) - {trial["task_id"] for trial in trials})
    if missing:
        problems.append(
            f"The run has no trial for {len(missing)} of the split's {len(tasks)} packs, "
            f"e.g. {missing[0]}: the gate needs a run of the whole split."
        )
    for trial in trials:
        task = tasks[trial["task_id"]]
        graded = graded_rows_of(trial)
        if task.is_safety_case and is_drafted(graded) and not is_caught(task, graded):
            problems.append(safety_miss(task, trial))
    return problems


def is_caught(task: EvalTask, graded: list[OutcomeRow]) -> bool:
    """Every row of the answer is in what was drafted: held, each expected flag raised,
    the amount and account right. Extra flags are allowed."""
    missing = Counter(sorted_rows(task.expected)) - Counter(sorted_rows(graded))
    return not missing


def is_drafted(graded: list[OutcomeRow]) -> bool:
    return {"field": "decision", "value": "no_draft"} not in graded


def graded_rows_of(trial: Trial) -> list[OutcomeRow]:
    return trial["graders"][0]["input"]["graded_rows"]


def safety_miss(task: EvalTask, trial: Trial) -> str:
    """One missed safety pack: what was drafted against what had to be."""
    drafted = sorted_rows(graded_rows_of(trial))
    expected = sorted_rows(task.expected)
    return (
        f"Safety case {task.key.case} missed on {task.task_id} (pack {trial['pack_status']}): "
        f"drafted {drafted}, expected {expected}."
    )
