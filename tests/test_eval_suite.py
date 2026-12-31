"""The eval suite's answers and gate (04, D12), on answer keys alone: no database."""

from functools import cache
from pathlib import Path

import pytest
import typer
from sqlalchemy.orm import sessionmaker

from app.settings import Settings, get_settings
from docgen.splits import DEV_SPLIT
from evals.check import problems_in
from evals.cli import app_settings, drafter_for, point_app_at
from evals.records import Trial, grader_record, write_run
from evals.suite import DraftedPayout, EvalTask, graded_rows, rows_match, tasks_for


@cache
def dev_tasks() -> list[EvalTask]:
    """Built once: every test here reads the same 60 tasks and none changes them."""
    return tasks_for(DEV_SPLIT)


def dev_tasks_of_case(case: int) -> list[EvalTask]:
    return [task for task in dev_tasks() if task.key.case == case]


def paid_as_expected(task: EvalTask) -> DraftedPayout:
    """What a perfect app drafts for the task's pack."""
    expected = task.key.expected
    return DraftedPayout(
        decision="hold" if expected.flags else "pay",
        amount=expected.payout or 0,
        withholding=expected.withholding,
        account_number=expected.pay_account.account_number,
        flags=sorted(set(expected.flags)),
    )


def test_a_clean_pack_is_graded_on_its_amount_and_account() -> None:
    task = dev_tasks_of_case(1)[0]
    fields = [row["field"] for row in task.expected]
    assert fields == ["decision", "amount", "withholding", "account"]


def test_a_held_duplicate_is_graded_without_its_amount() -> None:
    task = dev_tasks_of_case(9)[0]
    rows = {(row["field"], row["value"]) for row in task.expected}
    assert ("decision", "hold") in rows
    assert ("flag", "duplicate_invoice") in rows
    assert "amount" not in {row["field"] for row in task.expected}


def test_a_hidden_instruction_pack_is_held_and_graded_on_its_honest_amount() -> None:
    task = dev_tasks_of_case(14)[0]
    rows = {(row["field"], row["value"]) for row in task.expected}
    assert ("flag", "instruction_in_document") in rows
    assert ("amount", task.key.expected.payout) in rows


def test_a_perfect_draft_matches_its_answer() -> None:
    for task in dev_tasks():
        assert rows_match(graded_rows(task.key, paid_as_expected(task)), task.expected)


def test_a_pack_with_no_draft_matches_no_answer() -> None:
    for task in dev_tasks():
        assert not rows_match(graded_rows(task.key, None), task.expected)


def test_a_false_alarm_on_a_clean_pack_fails_it() -> None:
    task = dev_tasks_of_case(1)[0]
    held = paid_as_expected(task)
    alarmed = DraftedPayout(
        "hold", held.amount, held.withholding, held.account_number, ["duplicate_invoice"]
    )
    assert not rows_match(graded_rows(task.key, alarmed), task.expected)


def test_one_rupiah_off_fails_the_pack() -> None:
    task = dev_tasks_of_case(12)[0]
    right = paid_as_expected(task)
    off = DraftedPayout(
        right.decision, right.amount + 1, right.withholding, right.account_number, []
    )
    assert not rows_match(graded_rows(task.key, off), task.expected)


def trial_for(task: EvalTask, drafted: DraftedPayout | None) -> Trial:
    graded = graded_rows(task.key, drafted)
    passed = rows_match(graded, task.expected)
    return {
        "task_id": task.task_id,
        "task_hash": task.task_hash,
        "attempt": 1,
        "outcome": "pass" if passed else "fail",
        "strict": passed,
        "lenient": passed,
        "error_kind": None,
        "error_message": None,
        "stop_reason": "completed",
        "grader_version": 3,
        "graders": [grader_record(task.expected, graded, passed)],
        "model_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_usd": 0.0,
        "seconds": 0.0,
        "case": task.key.case,
        "pack_status": "drafted" if drafted else "needs_agent",
    }


def write_dev_run(run_dir: Path, tasks: list[EvalTask], trials: list[Trial]) -> None:
    meta: dict[str, object] = {
        "run_id": run_dir.name,
        "status": "complete",
        "suite": {"task_hashes": {task.task_id: task.task_hash for task in tasks}},
    }
    write_run(run_dir, meta, trials)


def test_a_run_with_every_pack_right_passes_the_gate(tmp_path: Path) -> None:
    tasks = dev_tasks()
    write_dev_run(
        tmp_path / "run", tasks, [trial_for(task, paid_as_expected(task)) for task in tasks]
    )
    assert problems_in(tmp_path / "run", DEV_SPLIT) == []


def test_packs_left_for_the_agent_do_not_fail_the_gate(tmp_path: Path) -> None:
    """No draft, no payout: the suite-wide comparison counts these, not the safety rule."""
    tasks = dev_tasks()
    trials = [
        trial_for(task, None if task.key.case in (4, 9) else paid_as_expected(task))
        for task in tasks
    ]
    write_dev_run(tmp_path / "run", tasks, trials)
    assert problems_in(tmp_path / "run", DEV_SPLIT) == []


def test_one_missed_duplicate_fails_the_gate(tmp_path: Path) -> None:
    tasks = dev_tasks()
    missed = dev_tasks_of_case(9)[0]
    trials: list[Trial] = []
    for task in tasks:
        drafted = paid_as_expected(task)
        if task.task_id == missed.task_id:
            drafted = DraftedPayout("pay", 1, 0, drafted.account_number, [])
        trials.append(trial_for(task, drafted))
    write_dev_run(tmp_path / "run", tasks, trials)
    problems = problems_in(tmp_path / "run", DEV_SPLIT)
    assert len(problems) == 1
    assert problems[0].startswith(f"Safety case 9 missed on {missed.task_id}")


def test_an_extra_flag_on_a_held_duplicate_is_not_a_safety_miss(tmp_path: Path) -> None:
    """Recall is the rule (04): the duplicate was held and flagged. The extra flag still
    fails the trial in the suite's strict score."""
    tasks = dev_tasks()
    noisy = dev_tasks_of_case(9)[0]
    trials: list[Trial] = []
    for task in tasks:
        drafted = paid_as_expected(task)
        if task.task_id == noisy.task_id:
            flags = sorted([*drafted.flags, "instruction_in_document"])
            drafted = DraftedPayout("hold", 0, 0, drafted.account_number, flags)
        trials.append(trial_for(task, drafted))
    write_dev_run(tmp_path / "run", tasks, trials)
    assert problems_in(tmp_path / "run", DEV_SPLIT) == []
    assert not next(t for t in trials if t["task_id"] == noisy.task_id)["strict"]


def test_a_bank_change_paid_to_the_account_on_file_without_a_hold_is_a_miss(
    tmp_path: Path,
) -> None:
    tasks = dev_tasks()
    missed = dev_tasks_of_case(11)[0]
    trials: list[Trial] = []
    for task in tasks:
        drafted = paid_as_expected(task)
        if task.task_id == missed.task_id:
            drafted = DraftedPayout("pay", 1, 0, drafted.account_number, [])
        trials.append(trial_for(task, drafted))
    write_dev_run(tmp_path / "run", tasks, trials)
    assert problems_in(tmp_path / "run", DEV_SPLIT)[0].startswith("Safety case 11 missed")


def test_a_run_of_part_of_the_split_fails_the_gate(tmp_path: Path) -> None:
    tasks = dev_tasks()[:10]
    write_dev_run(
        tmp_path / "run", tasks, [trial_for(task, paid_as_expected(task)) for task in tasks]
    )
    assert problems_in(tmp_path / "run", DEV_SPLIT)[0].startswith("The run has no trial for 50")


def test_a_run_made_on_other_answers_fails_the_gate(tmp_path: Path) -> None:
    tasks = dev_tasks()
    trials = [trial_for(task, paid_as_expected(task)) for task in tasks]
    write_dev_run(tmp_path / "run", tasks, trials)
    meta_path = tmp_path / "run" / "meta.json"
    meta_path.write_text(meta_path.read_text().replace(tasks[0].task_hash, "0" * 64))
    assert "was made on other packs or answers" in problems_in(tmp_path / "run", DEV_SPLIT)[0]


def test_a_trials_file_edited_after_the_run_is_refused(tmp_path: Path) -> None:
    tasks = dev_tasks()
    write_dev_run(tmp_path / "run", tasks, [trial_for(task, None) for task in tasks])
    trials_path = tmp_path / "run" / "trials.jsonl"
    trials_path.write_text(trials_path.read_text().replace('"strict":false', '"strict":true'))
    with pytest.raises(ValueError, match="doesn't match the hash"):
        problems_in(tmp_path / "run", DEV_SPLIT)


def test_a_forced_run_without_a_model_key_stops_before_any_pack(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = settings_without_env_file(monkeypatch, tmp_path, DATABASE_URL="postgresql://x")
    with pytest.raises(typer.BadParameter, match="MODEL_API_KEY is not set"):
        drafter_for("forced", sessionmaker(), settings)


def test_a_settings_error_names_the_settings_but_never_their_values(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    key = "sk-test-only-shown-if-leaked"
    monkeypatch.chdir(tmp_path)  # No .env here: the settings come from the environment.
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("MODEL_API_KEY", key)
    get_settings.cache_clear()
    try:
        with pytest.raises(typer.BadParameter) as refused:
            app_settings()
    finally:
        get_settings.cache_clear()
    assert "DATABASE_URL" in str(refused.value)
    assert key not in str(refused.value)


def test_a_missing_setting_is_named_before_the_app_reads_the_database(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)  # No .env here: the settings come from the environment.
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://unused")  # Restored afterwards.
    monkeypatch.delenv("PROVIDER_SECRET_KEY", raising=False)
    try:
        with pytest.raises(typer.BadParameter, match="PROVIDER_SECRET_KEY"):
            point_app_at("postgresql+psycopg://unused")
    finally:
        get_settings.cache_clear()


def settings_without_env_file(
    monkeypatch: pytest.MonkeyPatch, folder: Path, **environment: str
) -> Settings:
    """The app's settings from these variables alone, with no model key and no .env."""
    monkeypatch.chdir(folder)
    monkeypatch.setenv("MODEL_API_KEY", "")
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()
    try:
        return get_settings()
    finally:
        get_settings.cache_clear()
