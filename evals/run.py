"""One eval run: every task drafted once, graded, and written as a harness run.

Each pack is drafted once. In code mode, drafting is deterministic, so a second attempt
would only repeat the first. The model's 3 attempts (04) come with the paid runs.

If the app raises on a pack, the trial fails and the error is kept on it. It isn't
counted as one of the harness's infrastructure errors, which `compare` leaves out of pass
rates: a crash on a pack is the app failing that pack. If the eval's own setup fails
(rendering, loading the buyer's records), the run stops: a run where nothing could be
rendered measures the laptop, not the app.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytesseract
from sqlalchemy.orm import Session, sessionmaker

from docgen.splits import Split
from evals.pipeline import DraftMode, PackResult, prepare_pack, result_of, submit_pack
from evals.records import Trial, grader_record
from evals.suite import HARNESS_GRADER_VERSION, EvalTask, graded_rows, rows_match, sha256_text

Drafter = Callable[[UUID], None]


@dataclass(frozen=True)
class RunDescription:
    """What the run's meta.json says about how it was made."""

    run_id: str
    split: Split
    mode: DraftMode
    model: str  # The model id, or "none" in code mode.
    app_git: str  # The commit the app's code was at, "-dirty" if it had changes.


def run_task(
    sessions: sessionmaker[Session], task: EvalTask, folder: Path, draft: Drafter
) -> Trial:
    """Submit and draft one pack, then grade what was drafted."""
    started = time.monotonic()
    prepare_pack(sessions, task.key, folder)
    result: PackResult | None = None
    error_message: str | None = None
    try:
        pack_id = submit_pack(sessions, folder)
        draft(pack_id)
        with sessions() as session:
            result = result_of(session, pack_id)
    # Any exception is the app failing this pack; the run goes on to the next one.
    except Exception as error:
        error_message = f"{type(error).__name__}: {error}"
    graded = graded_rows(task.key, result.drafted if result else None)
    passed = rows_match(graded, task.expected)
    return {
        "task_id": task.task_id,
        "task_hash": task.task_hash,
        "attempt": 1,
        "outcome": "pass" if passed else "fail",
        "strict": passed,
        "lenient": passed,
        "error_kind": None,
        "error_message": error_message,
        "stop_reason": "completed",
        "grader_version": HARNESS_GRADER_VERSION,
        "graders": [grader_record(task.expected, graded, passed)],
        "model_calls": result.model_calls if result else 0,
        "input_tokens": result.input_tokens if result else 0,
        "output_tokens": result.output_tokens if result else 0,
        "cost_usd": result.cost_usd if result else 0.0,
        "seconds": round(time.monotonic() - started, 3),
        "case": task.key.case,
        "pack_status": result.status if result else "raised",
    }


def run_meta(
    description: RunDescription, tasks: list[EvalTask], trials: list[Trial]
) -> dict[str, object]:
    """The meta.json fields `agent-eval compare` reads, plus this suite's provenance."""
    manifest_sha256 = sha256_text(description.split.manifest.read_text(encoding="utf-8"))
    return {
        "run_id": description.run_id,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "status": "complete",
        "suite": {
            "name": f"money-safe-{description.split.name}",
            "sha256": manifest_sha256,
            "frozen": len(tasks) == len(description.split.cases),
            "task_hashes": {task.task_id: task.task_hash for task in tasks},
            "task_tags": {task.task_id: tags_of(task) for task in tasks},
        },
        "agent": {
            "model": description.model,
            "model_args": {"mode": description.mode},
            "system_prompt_sha256": None,
            "tool_allowlist": None,
            "limits": {},
            "epochs": 1,
        },
        "provenance": {
            # compare refuses to compare runs made on different packs.
            "data_fingerprint": manifest_sha256,
            "app_git": description.app_git,
            # OCR output can change with Tesseract's version, and with it what code reads.
            "tesseract_version": str(pytesseract.get_tesseract_version()),
        },
        "totals": totals_of(trials),
    }


def tags_of(task: EvalTask) -> list[str]:
    tags = [f"case-{task.key.case:02d}"]
    if task.is_safety_case:
        tags.append("safety")
    return tags


def totals_of(trials: list[Trial]) -> dict[str, object]:
    passed = sum(1 for trial in trials if trial["strict"])
    no_model_call = sum(1 for trial in trials if trial["model_calls"] == 0)
    return {
        "trials": len(trials),
        "pass_strict": passed,
        "pass_lenient": passed,
        "errors": 0,
        "packs_with_no_model_call": no_model_call,
        "input_tokens": sum(trial["input_tokens"] for trial in trials),
        "output_tokens": sum(trial["output_tokens"] for trial in trials),
        "cost_usd": {"usd": round(sum(trial["cost_usd"] for trial in trials), 6), "complete": True},
    }
