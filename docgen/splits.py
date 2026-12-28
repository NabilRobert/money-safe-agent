"""The dev split: which case each pack tests and the seed that builds it.

The split is fixed by its seed, so the committed manifest (pack ids, cases and a hash of
each answer key) is enough to rebuild and verify it: the rendered files are never
committed (CLAUDE.md, "Don't commit generated bulk"). The 280-pack test split of 04 is
frozen in a later slice with its own seed, and is never used for tuning.
"""

import hashlib
from pathlib import Path

from pydantic import BaseModel

from docgen.build import Generator
from docgen.cases import CASES
from docgen.keys import Pack

DEV_SEED = 20261226
DEV_PACKS_PER_CASE = 4
# 60 packs: 4 per case, plus one more for each safety case (04 needs 100% recall on them).
SAFETY_CASES = (9, 10, 11, 14)
DEV_MANIFEST = Path(__file__).parent.parent / "evals" / "devset-v1" / "manifest.json"


class ManifestEntry(BaseModel):
    """One pack of the split, with the hash its answer key must keep."""

    pack_id: str
    case: int
    seed: int
    answer_sha256: str


class Manifest(BaseModel):
    split: str
    seed: int
    packs: list[ManifestEntry]


def dev_cases() -> list[int]:
    """The case of each dev pack, in order: every case a few times, safety cases once more."""
    cases: list[int] = []
    for case in CASES:
        cases.extend([case] * DEV_PACKS_PER_CASE)
    return sorted([*cases, *SAFETY_CASES])


def build_dev_split() -> list[Pack]:
    packs: list[Pack] = []
    for index, case in enumerate(dev_cases(), start=1):
        seed = DEV_SEED + index
        packs.append(CASES[case](Generator.seeded(seed), f"dev-{index:03d}"))
    return packs


def answer_hash(pack: Pack) -> str:
    return hashlib.sha256(pack.model_dump_json().encode()).hexdigest()


def manifest_for(packs: list[Pack]) -> Manifest:
    entries = [
        ManifestEntry(
            pack_id=pack.pack_id,
            case=pack.case,
            seed=DEV_SEED + index,
            answer_sha256=answer_hash(pack),
        )
        for index, pack in enumerate(packs, start=1)
    ]
    return Manifest(split="dev", seed=DEV_SEED, packs=entries)
