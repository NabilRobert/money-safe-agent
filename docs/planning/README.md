# Planning: money-safe-agent

An AI agent that does the paperwork of paying suppliers, inside a payments system that
code the agent can't touch keeps correct. The agent reads an Indonesian supplier's
documents (purchase order, delivery note, invoice, faktur pajak) and drafts a rupiah payout.
A person approves it. A durable workflow pays through a payout provider's test mode, writes a
double-entry ledger, and reconciles the ledger against the provider's report every night.

The claim the project has to prove: **no payout is ever paid twice, lost, or booked wrong,
even when the model, the provider or the process fails partway.**

Synthetic data and test-mode money only. No real company, person or bank account.

## Documents

| File | What it answers |
|---|---|
| [01-problem.md](01-problem.md) | Why this problem, with the public posts that show it |
| [02-how-real-payments-work.md](02-how-real-payments-work.md) | How a supplier payment really runs in Indonesia, from regulations and provider docs |
| [03-architecture-and-slices.md](03-architecture-and-slices.md) | The flow, the parts, and three weeks of slices (a deployed slice first) |
| [04-data-and-evals.md](04-data-and-evals.md) | How the synthetic documents stay close to real ones, and the eval set |
| [05-run-it-proof.md](05-run-it-proof.md) | Tests, CI eval gate, tracing, cost cap, runbook, incident write-up, privacy |
| [06-design-doc-outline.md](06-design-doc-outline.md) | Trade-offs, what breaks at 10x load, what's next |
| [07-demo.md](07-demo.md) | The two-minute demo |
| [08-decisions.md](08-decisions.md) | Phase 5 decisions with the options considered, and the reuse map |
| [09-related-research.md](09-related-research.md) | The papers behind the design, and the gaps where none exist |

## Status

- Target, shape and frameworks approved on 2026-12-25.
- Whole plan reviewed on 2026-12-26: code-first reading to keep model cost near zero, payout
  attempts, the bank-change flow, two more eval cases, and the research doc (D21–D26).
- Xendit test account created at slice 6 (D32). Nightly reconciliation built at slice 7
  (D33). Still open: the questions listed at the end of [08-decisions.md](08-decisions.md).
