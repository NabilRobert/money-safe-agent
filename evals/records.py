"""Eval runs on disk, in agent-eval-harness's run format (its ADR-004, schema version 1).

A run is a folder with `trials.jsonl` (one trial per line) and `meta.json`, which carries
the trials file's hash. The harness's `agent-eval compare` reads two of these and decides
whether the second is worse (D12).

Written here rather than with the harness's own `write_run`: the harness pins openai and
mcp at versions this project has moved past, so the two can't share one environment. CI
runs the harness in an environment of its own (`uvx`), and its `compare` refusing a run
is what would catch the two formats drifting apart.
"""

import json
import os
from pathlib import Path
from typing import Final, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, TypeAdapter

from evals.suite import OutcomeRow, compact_json, sha256_text

SCHEMA_VERSION: Final = 1
TrialOutcome = Literal["pass", "fail"]


class ResultSpec(TypedDict):
    expected: list[OutcomeRow]


class GradedInput(TypedDict):
    graded_rows: list[OutcomeRow]


class GraderRecord(TypedDict):
    """One grader's verdict and what it was given, so the harness can regrade it."""

    kind: Literal["result_match"]
    spec: ResultSpec
    input: GradedInput
    strict: bool
    lenient: bool


class Trial(TypedDict):
    """One pack drafted once. The harness reads the fields up to `seconds`; `case` and
    `pack_status` are this suite's own."""

    task_id: str
    task_hash: str
    attempt: int
    outcome: TrialOutcome
    strict: bool
    lenient: bool
    error_kind: None  # The harness's infrastructure errors; code mode has none.
    error_message: str | None  # Why the app raised, when it did; the trial then fails.
    stop_reason: Literal["completed"]
    grader_version: int
    graders: list[GraderRecord]
    model_calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    seconds: float
    case: int
    pack_status: str


def grader_record(
    expected: list[OutcomeRow], graded: list[OutcomeRow], passed: bool
) -> GraderRecord:
    return {
        "kind": "result_match",
        "spec": {"expected": expected},
        "input": {"graded_rows": graded},
        # Lenient equals strict here: there is no lenient reading of a wrong rupiah.
        "strict": passed,
        "lenient": passed,
    }


class SuiteMeta(BaseModel):
    model_config = ConfigDict(extra="allow")

    task_hashes: dict[str, str]


class RunMeta(BaseModel):
    """The parts of a run's meta.json this suite reads back; the rest is for the harness."""

    model_config = ConfigDict(extra="allow")

    run_id: str
    trials_sha256: str
    suite: SuiteMeta


TRIAL_ADAPTER: Final = TypeAdapter(Trial)


def trials_text(trials: list[Trial]) -> str:
    """One compact JSON line per trial, as the harness writes them."""
    return "".join(compact_json(trial) + "\n" for trial in trials)


def write_run(run_dir: Path, meta: dict[str, object], trials: list[Trial]) -> None:
    """Trials first, then the meta that vouches for them, each swapped in whole. A crash
    between the two leaves a hash that doesn't match, which `compare` refuses."""
    text = trials_text(trials)
    full_meta = {**meta, "schema_version": SCHEMA_VERSION, "trials_sha256": sha256_text(text)}
    run_dir.mkdir(parents=True, exist_ok=True)
    replace_file(run_dir / "trials.jsonl", text)
    replace_file(run_dir / "meta.json", json.dumps(full_meta, indent=2, ensure_ascii=False) + "\n")


def read_run(run_dir: Path) -> tuple[RunMeta, list[Trial]]:
    """A run's meta and trials. Raises ValueError (Pydantic's ValidationError is one) if
    a file is malformed or the trials don't match the hash in the meta."""
    meta = RunMeta.model_validate_json((run_dir / "meta.json").read_text(encoding="utf-8"))
    text = (run_dir / "trials.jsonl").read_text(encoding="utf-8")
    if sha256_text(text) != meta.trials_sha256:
        raise ValueError(f"{run_dir}: trials.jsonl doesn't match the hash in meta.json.")
    trials = [TRIAL_ADAPTER.validate_json(line) for line in text.splitlines() if line.strip()]
    return meta, trials


def replace_file(path: Path, text: str) -> None:
    """Write then rename, so the file is the old one or the new one in full."""
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)
