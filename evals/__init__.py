"""The eval suite (04, D12): every pack of a split through the app, graded on its payout.

- `suite.py`: one task per pack, with the rows a correct payout has.
- `pipeline.py`: one pack through the app's own code, and the rows its payout has.
- `records.py`: runs written in agent-eval-harness's format, so `agent-eval compare` can
  gate on them in CI with no key and no network.
- `check.py`: the gate's own rule, which the harness hasn't: no miss on a safety case.
- `cli.py`: `money-safe-eval run` and `money-safe-eval check`.

The manifests and the committed runs sit next to the code: `devset-v1/`, `evalset-v1/`
and `runs/`.
"""
