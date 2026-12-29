"""The two splits of 04: which case each pack tests and the seed that builds it.

- **dev** (60 packs): for tuning prompts and rules.
- **test** (`evalset-v1`, 280 packs, 20 per case): the eval set. Never used for tuning.

A split is fixed by its seed, so the committed manifest (pack ids, cases and a hash of
each answer key) is enough to rebuild and verify it: the rendered files are never
committed (CLAUDE.md, "Don't commit generated bulk").
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from docgen.build import Generator
from docgen.cases import CASES
from docgen.keys import Pack

DEV_SEED = 20261226
DEV_PACKS_PER_CASE = 4
# Seeds 2026122801 onwards: far from the dev split's 20261227-20261286, so no pack is in both.
TEST_SEED = 2026122800
TEST_PACKS_PER_CASE = 20
# The dev split has one more pack for each safety case (04 needs 100% recall on them).
SAFETY_CASES = (9, 10, 11, 14)
EVALS_DIR = Path(__file__).parent.parent / "evals"
DEV_MANIFEST = EVALS_DIR / "devset-v1" / "manifest.json"
TEST_MANIFEST = EVALS_DIR / "evalset-v1" / "manifest.json"

SplitName = Literal["dev", "test"]


class ManifestEntry(BaseModel):
    """One pack of the split, with the hash its answer key must keep."""

    pack_id: str
    case: int
    seed: int
    answer_sha256: str


class Manifest(BaseModel):
    split: SplitName
    seed: int
    packs: list[ManifestEntry]


@dataclass(frozen=True)
class Split:
    """A split's name (also its pack ids' prefix), base seed, cases and manifest file."""

    name: SplitName
    seed: int
    cases: tuple[int, ...]
    manifest: Path


def dev_cases() -> list[int]:
    """The case of each dev pack, in order: every case a few times, safety cases once more."""
    cases: list[int] = []
    for case in CASES:
        cases.extend([case] * DEV_PACKS_PER_CASE)
    return sorted([*cases, *SAFETY_CASES])


def test_cases() -> list[int]:
    """The case of each test pack, in order: 20 of every case."""
    cases: list[int] = []
    for case in CASES:
        cases.extend([case] * TEST_PACKS_PER_CASE)
    return sorted(cases)


DEV_SPLIT = Split(name="dev", seed=DEV_SEED, cases=tuple(dev_cases()), manifest=DEV_MANIFEST)
TEST_SPLIT = Split(name="test", seed=TEST_SEED, cases=tuple(test_cases()), manifest=TEST_MANIFEST)
SPLITS: dict[SplitName, Split] = {"dev": DEV_SPLIT, "test": TEST_SPLIT}


def build_split(split: Split) -> list[Pack]:
    """Each pack's answer key, built from the split's seed: pack n uses seed + n."""
    packs: list[Pack] = []
    for index, case in enumerate(split.cases, start=1):
        seed = split.seed + index
        packs.append(CASES[case](Generator.seeded(seed), f"{split.name}-{index:03d}"))
    return packs


def build_dev_split() -> list[Pack]:
    return build_split(DEV_SPLIT)


def answer_hash(pack: Pack) -> str:
    return hashlib.sha256(pack.model_dump_json().encode()).hexdigest()


def manifest_for(packs: list[Pack], split: Split = DEV_SPLIT) -> Manifest:
    entries = [
        ManifestEntry(
            pack_id=pack.pack_id,
            case=pack.case,
            seed=split.seed + index,
            answer_sha256=answer_hash(pack),
        )
        for index, pack in enumerate(packs, start=1)
    ]
    return Manifest(split=split.name, seed=split.seed, packs=entries)
