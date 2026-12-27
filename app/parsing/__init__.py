"""Yosan's amount parser, copied with attribution (D11).

`amount.py`, `numbers.py` and `spelled.py` are ava-finance-agent's `src/ava/parsing/`
files at commit e57dde8, unchanged except for their import paths, so a diff against
upstream stays small. Fixes found here are reported to Yosan's owner, not made only here.
The deterministic checks use it to re-read every amount the agent or the reading ladder
claims (03, step 3).
"""
