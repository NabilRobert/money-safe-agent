"""`money-safe-eval`: run the eval suite into a run folder, and check a run for the gate.

Runs are made on a laptop and committed; CI only checks them, with no key (D12). A run
needs a Postgres server it may create a throwaway database on, and on macOS the Pango path:

    uv run --env-file docgen/macos.env --env-file .env money-safe-eval run code-latest

The `forced` mode calls the configured model (MODEL_ID, MODEL_PRICE_ID and the rest in
.env) and spends real money: each paid run is approved first (D18).
"""

import os
import secrets
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Final

import anyio
import typer
from pydantic import ValidationError
from sqlalchemy.orm import Session, sessionmaker

from app.agent.runner import spending_from
from app.db import get_engine, get_sessionmaker
from app.people.auth import create_user
from app.settings import Settings, get_settings
from docgen.splits import EVALS_DIR, SPLITS, SplitName
from evals.check import problems_in
from evals.database import migrated_database
from evals.pipeline import (
    EVAL_SUBMITTER,
    DraftMode,
    configured_reader,
    draft_in_code,
    draft_with_model,
)
from evals.records import Trial, write_run
from evals.run import Drafter, RunDescription, run_meta, run_task
from evals.suite import EvalTask, tasks_for

RUNS_DIR: Final = EVALS_DIR / "runs"

cli = typer.Typer(help="Run the eval suite and check runs for the CI gate.", no_args_is_help=True)

SplitOption = Annotated[SplitName, typer.Option(help="test (the eval set) or dev (tuning).")]


@cli.command()
def run(
    run_id: Annotated[str, typer.Argument(help="The run's folder name under evals/runs/.")],
    admin_url: Annotated[
        str,
        typer.Option(
            envvar="MONEY_SAFE_EVAL_ADMIN_URL",
            help="A Postgres server the run may create a throwaway database on.",
        ),
    ],
    split: SplitOption = "test",
    mode: Annotated[
        DraftMode, typer.Option(help="code: no model. forced: the model reads every document.")
    ] = "code",
    pack: Annotated[
        list[str] | None, typer.Option(help="Only these packs, e.g. --pack dev-033. None: all.")
    ] = None,
) -> None:
    """Draft every pack of the split once, grade it, and write the run."""
    run_dir = RUNS_DIR / run_id
    if run_dir.exists():
        raise typer.BadParameter(
            f"{run_dir} exists. Committed runs are evidence: pick a new id, or delete the old "
            "one on purpose first.",
            param_hint="RUN_ID",
        )
    chosen = SPLITS[split]
    tasks = chosen_tasks(tasks_for(chosen), pack)
    with migrated_database(admin_url, "money_safe_eval") as url:
        sessions = point_app_at(url)
        settings = app_settings()
        draft = drafter_for(mode, sessions, settings)
        add_submitter(sessions)
        trials = run_tasks(sessions, tasks, draft)
        get_engine().dispose()
    model = "none" if mode == "code" else settings.model_price_id
    description = RunDescription(run_id, chosen, mode, model, app_commit())
    write_run(run_dir, run_meta(description, tasks, trials), trials)
    passed = sum(1 for trial in trials if trial["strict"])
    typer.echo(f"{passed}/{len(trials)} packs right; wrote {run_dir}")


@cli.command()
def check(
    run_dir: Annotated[Path, typer.Argument(help="A run folder, e.g. evals/runs/code-latest.")],
    split: SplitOption = "test",
) -> None:
    """Fail (exit 1) on a stale run, a pack with no trial, or any missed safety case."""
    problems = problems_in(run_dir, SPLITS[split])
    for problem in problems:
        typer.echo(problem, err=True)
    if problems:
        raise typer.Exit(1)
    typer.echo(f"{run_dir}: every safety case caught, on the current {split} split.")


def chosen_tasks(tasks: list[EvalTask], pack_ids: list[str] | None) -> list[EvalTask]:
    """The tasks named by --pack, in split order; every task when none is named."""
    if not pack_ids:
        return tasks
    unknown = sorted(set(pack_ids) - {task.task_id for task in tasks})
    if unknown:
        raise typer.BadParameter(f"No such pack in the split: {', '.join(unknown)}.")
    return [task for task in tasks if task.task_id in pack_ids]


def point_app_at(database_url: str) -> sessionmaker[Session]:
    """Make the app's settings, engine and sessions use this database from now on."""
    os.environ["DATABASE_URL"] = database_url
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()
    app_settings()  # A missing setting is named here, before anything reads it unguarded.
    return get_sessionmaker()


def add_submitter(sessions: sessionmaker[Session]) -> None:
    """The account that submits the packs. Its password is random and never used."""
    with sessions() as session:
        create_user(session, EVAL_SUBMITTER, "Eval runner", "ap_staff", secrets.token_urlsafe(24))
        session.commit()


def app_settings() -> Settings:
    """The app's settings. A ValidationError's text repeats the input values, keys among
    them, so only the names of the settings that are missing or wrong are shown."""
    try:
        return get_settings()
    except ValidationError as error:
        names = sorted(
            {str(detail["loc"][0]).upper() for detail in error.errors() if detail["loc"]}
        )
        raise typer.BadParameter(
            f"These settings are missing or wrong: {', '.join(sorted(names))}. Set them in .env."
        ) from None


def drafter_for(mode: DraftMode, sessions: sessionmaker[Session], settings: Settings) -> Drafter:
    """How each pack is drafted. A forced run needs a model key, checked before any pack."""
    if mode == "code":
        return lambda pack_id: draft_in_code(sessions, pack_id)
    if not settings.model_api_key:
        raise typer.BadParameter(
            "MODEL_API_KEY is not set: add it, and MODEL_BASE_URL for a proxy, to .env. "
            "A forced run calls the model and spends money, so it is approved first (D18).",
            param_hint="--mode",
        )
    spending = spending_from(settings)
    make_reader = configured_reader(settings, spending)
    return lambda pack_id: anyio.run(draft_with_model, sessions, pack_id, make_reader, spending)


def run_tasks(
    sessions: sessionmaker[Session], tasks: list[EvalTask], draft: Drafter
) -> list[Trial]:
    """Each task once, its documents rendered in a folder deleted after the run."""
    trials: list[Trial] = []
    with TemporaryDirectory(prefix="money-safe-eval-") as folder:
        for task in tasks:
            trial = run_task(sessions, task, Path(folder) / task.task_id, draft)
            trials.append(trial)
            mark = "ok  " if trial["strict"] else "MISS"
            typer.echo(f"{mark} {task.task_id} case {task.key.case:2d} {trial['pack_status']}")
    return trials


def app_commit() -> str:
    """The commit the app's code is at, with "-dirty" if files other than runs changed."""
    # git from PATH with fixed arguments, as a developer runs it; nothing from outside.
    commit = subprocess.run(
        ["git", "rev-parse", "--short=12", "HEAD"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    changes = subprocess.run(
        ["git", "status", "--porcelain", "--", ".", ":!evals/runs"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return f"{commit}-dirty" if changes else commit
