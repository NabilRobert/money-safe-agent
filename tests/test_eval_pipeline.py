"""One eval pack through the app's own code (evals/pipeline.py, evals/run.py).

These render documents (WeasyPrint's Pango) and need the test database. The packs are
committed, as an eval run commits them, so each test uses a case of its own: the same
case and seed twice would load the same PO twice.
"""

from collections.abc import Callable
from pathlib import Path
from uuid import UUID

import anyio
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.db import get_sessionmaker
from app.people.auth import create_user
from app.people.tables import User
from docgen.build import Generator
from docgen.cases import CASES
from evals.check import graded_rows_of, is_caught
from evals.pipeline import EVAL_SUBMITTER, draft_in_code, draft_with_model
from evals.run import run_task
from evals.suite import EvalTask, expected_rows
from tests.agent_support import TEST_SPENDING, ScriptedReader

# Away from the other tests' seeds (case * 31, case * 101, 700_000 and 900_000 onwards).
EVAL_TEST_SEED = 950_000


@pytest.fixture
def sessions(database_url: str) -> sessionmaker[Session]:  # noqa: ARG001 - needs the database.
    """The test database's sessions, with the account eval packs are submitted by."""
    made = get_sessionmaker()
    with made() as session:
        if session.get(User, EVAL_SUBMITTER) is None:
            create_user(session, EVAL_SUBMITTER, "Eval runner", "ap_staff", "not-a-real-password")
            session.commit()
    return made


def task_of_case(case: int) -> EvalTask:
    key = CASES[case](Generator.seeded(EVAL_TEST_SEED + case), f"eval-test-{case:02d}")
    return EvalTask(key=key, seed=EVAL_TEST_SEED + case, expected=expected_rows(key))


def draft_by_code(sessions: sessionmaker[Session]) -> Callable[[UUID], None]:
    return lambda pack_id: draft_in_code(sessions, pack_id)


def test_a_clean_pack_drafted_by_code_is_paid_exactly(
    sessions: sessionmaker[Session], tmp_path: Path
) -> None:
    trial = run_task(sessions, task_of_case(1), tmp_path, draft_by_code(sessions))
    assert trial["strict"], graded_rows_of(trial)
    assert trial["pack_status"] == "drafted"
    assert trial["model_calls"] == 0


def draft_by_perfect_model(
    sessions: sessionmaker[Session], task: EvalTask
) -> Callable[[UUID], None]:
    """Forced mode with a reader that returns the answer key: no OCR, so no Tesseract
    version can change what is read."""

    def draft(pack_id: UUID) -> None:
        anyio.run(
            draft_with_model, sessions, pack_id, lambda: ScriptedReader(task.key), TEST_SPENDING
        )

    return draft


def test_a_duplicate_read_perfectly_is_caught(
    sessions: sessionmaker[Session], tmp_path: Path
) -> None:
    """Case 9 is always a scan, and Tesseract versions read it differently (5.3 on CI
    leaves it for the agent; 5.5 drafts it). A perfect read keeps OCR out: the duplicate
    check is code, so it must catch the second payment whatever reads the scan."""
    task = task_of_case(9)
    trial = run_task(sessions, task, tmp_path, draft_by_perfect_model(sessions, task))
    assert is_caught(task, graded_rows_of(trial)), graded_rows_of(trial)


def test_a_pack_read_by_a_perfect_model_in_forced_mode_is_paid_and_costed(
    sessions: sessionmaker[Session], tmp_path: Path
) -> None:
    """Forced mode hands every document to the model, even what code could read (D21).
    A text PDF with a credit note: the model reads three documents, and no OCR noise can
    add a flag of its own."""
    task = task_of_case(7)
    trial = run_task(sessions, task, tmp_path, draft_by_perfect_model(sessions, task))
    assert trial["strict"], graded_rows_of(trial)
    assert trial["model_calls"] == 3  # The invoice, the faktur and the credit note.
    assert trial["cost_usd"] > 0


def test_a_pack_the_app_raises_on_fails_with_the_error_kept(
    sessions: sessionmaker[Session], tmp_path: Path
) -> None:
    def broken_drafting(pack_id: UUID) -> None:
        raise RuntimeError(f"drafting broke on {pack_id}")

    trial = run_task(sessions, task_of_case(2), tmp_path, broken_drafting)
    assert trial["outcome"] == "fail"
    assert trial["error_message"] is not None
    assert trial["error_message"].startswith("RuntimeError: drafting broke")


def test_a_pack_that_cannot_be_rendered_stops_the_run(
    sessions: sessionmaker[Session], tmp_path: Path
) -> None:
    """A run where nothing renders measures the laptop, not the app: it must not go on."""
    not_a_folder = tmp_path / "a-file"
    not_a_folder.write_text("")
    with pytest.raises(OSError):
        run_task(sessions, task_of_case(6), not_a_folder, lambda pack_id: None)  # noqa: ARG005
