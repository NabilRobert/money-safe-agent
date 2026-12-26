# 06. Design doc outline

The full design doc (`docs/design.md`) is written in slice 8 from what was actually built.
This is its outline and the points each section must cover.

## 1. Context and goal

- The problem from [01](01-problem.md), in one paragraph.
- The one claim: no payout paid twice, lost or booked wrong under failure.
- Non-goals: real money, FX, cards, tax filing.
- The research behind the design, and where none exists: [09](09-related-research.md).

## 2. Design at a glance

- The flow diagram and payout state machine from [03](03-architecture-and-slices.md).
- Where the model is allowed to act and where it isn't, as a table.

## 3. Key trade-offs

| Decision | Chosen | Given up | Why it's acceptable here |
|---|---|---|---|
| Workflow engine | DBOS (library, state in Postgres) | Temporal's separate server, UI, and multi-language workers | One small server; the workflow state lives beside the ledger, so a single backup covers both |
| Step semantics | at-least-once steps plus our own idempotency | exactly-once side effects, which no engine can give for an outside API | The provider's idempotency key plus a `reference_id` lookup before retry closes the gap |
| Ledger | built in Postgres with database constraints | the throughput and built-in features of TigerBeetle or Formance | The ledger is what the project demonstrates; volumes are tiny |
| Post on success, park in transit | a clearing account (Kliring Payout) and more entries | simpler "post on create" | Posting on create books failed payouts as paid, the most common real mismatch |
| Agent drafts, code decides | deterministic re-checks of every number | letting the model's output stand | A wrong rupiah amount is never acceptable; the model is trusted only for reading |
| Reading | code first, the model last (D21) | one model call that reads everything | Most packs cost nothing, and every number passes through code anyway; the model's own accuracy is still measured with the model forced on |
| Where the bank account comes from | always the supplier record (D26) | letting the draft name an account | An injected or forged account has nowhere to go, even if the injection scan misses it |
| Retries | a new attempt with a new idempotency key (D22) | reusing the payout's key | The provider returns the old failed payout for a reused key |
| Webhook token | Xendit's static token, constant-time compare | request signatures | The provider doesn't offer signatures; the doc notes the risk and the mitigation (reconcile everything) |
| Synthetic data | generated packs with a written answer key | real invoices | No public set exists, and real ones carry personal data |

## 4. Failure analysis

A table of each failure from [02](02-how-real-payments-work.md#7-what-goes-wrong-in-reconciliation)
and the fake bank's list, with what the system does and the test that proves it.

## 5. What breaks at 10x load

The design is sized for a few hundred payouts a day. At 10x (thousands a day, bursts at
month end):

| What breaks first | Why | Fix |
|---|---|---|
| Contention on the "payouts in transit" and provider-balance accounts | every payout writes the same few account rows if balances are kept as running totals | don't keep running balances on hot accounts; derive balances from entries, or shard them into sub-accounts summed on read |
| Model rate limits and cost at month end | packs arrive in bursts | most packs need no model call (D21); queue the rest with a concurrency limit |
| Webhook bursts | providers retry, so outages create waves | intake stays thin (store, ack, queue); processing runs at a set concurrency through DBOS queues |
| Reconciliation runtime | one big nightly pull | pull incrementally by hour; the 92-day report window becomes a limit for backfills |
| Single Postgres | ledger, workflow state and app share one instance | first a read replica for reconciliation and reports; then a separate database for workflow state |
| Approval as a bottleneck | people, not machines | batch approval of clean, low-value payouts under a rule, keeping single approval above a threshold |

## 6. Security

- The agent's permissions as a table.
- The gateway policy file.
- The injection test cases, and why `draft_payout` takes no account number (D26).
- Why the checker is a person, not a second model ([09](09-related-research.md)).
- How live keys are refused.
- What the audit log holds and what it doesn't.

## 7. Operations

The runbook, alerts, backups and restore, and the cost cap, with links.

## 8. What's next

- **More providers:** a second provider (Midtrans or Flip) behind the same client
  interface, with routing by bank and amount.
- **Payment rails:** SNAP-style bank APIs (BI's open-API standard) as a direct rail.
- **Supplier data:** an account-name check before approval through a provider's inquiry
  endpoint.
- **Tax:** withholding slips (BPPU) generated and the monthly deposit scheduled.
- **Batched payouts:** one payout covering several invoices to the same supplier. It saves
  transfer fees but complicates matching and reconciliation.
- **Approval limits:** an amount above a threshold (e.g. Rp100 juta) needs a second
  approver.
- **Debugging regressions:** use agent-bisect on eval regressions to find the step that broke.
- **Workflow engine:** a Temporal version of the payout workflow, if a target team runs
  Temporal (covered by Project 21 in Go).
