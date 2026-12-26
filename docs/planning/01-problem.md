# 01. The problem

## In one paragraph

Companies in Southeast Asia now run AI agents on shared internal platforms: one model
gateway, one trace, an eval set that blocks releases. Those platforms are written for agents
that read and answer. Once an agent's output can move money, three harder questions
appear. Who approves? What happens when a step fails halfway? How do the books prove nothing
was paid twice? Payments teams answer those with idempotent writes, ledgers and
reconciliation. Agent teams mostly haven't joined the two yet. This project joins them at
small scale and shows the joint holding under failure.

## Evidence from public engineering posts

- **Grab's agent platform** describes one OpenAI-compatible gateway for all model calls,
  one end-to-end trace, an evals hub, and sandboxed agents with per-agent audit logs. It
  doesn't describe controls for agents whose actions move money.
  [How Grab builds and runs AI agents at scale](https://engineering.grab.com/how-grab-builds-and-runs-ai-agents-at-scale),
  [Palana architecture](https://engineering.grab.com/part-2-palana-architecture).
- **Halodoc's shared agent platform** describes 9–10 production agents, a validator that
  strips claims not backed by tool results, and business rules kept in code. It lists role-based
  access and human-in-the-loop confirmation as **planned**.
  [One platform for all AI agents](https://blogs.halodoc.io/one-platform-for-all-ai-agents-at-haldoc/).
- **Payout providers' own docs** show the failure modes an agent's payout must survive:
  - asynchronous results;
  - webhooks that arrive late, twice or out of order;
  - "succeeded" payouts that later reverse;
  - idempotency keys with no published retention window.

  See [02-how-real-payments-work.md](02-how-real-payments-work.md).
- **Duplicate or erroneous payments** are a known cost in accounts payable. APQC's
  practitioner surveys put them at about 0.8–2% of disbursements, as quoted by
  [CFO.com](https://www.cfo.com/news/metric-of-the-month-detect-and-prevent-duplicate-or-erroneous-payments/)
  *(unverified: APQC's own page wasn't readable, and no peer-reviewed rate exists; see
  [09](09-related-research.md))*. It's a US figure; no Indonesian figure was found.

## Who has this problem

An accounts-payable team at a small Indonesian business. Every week it receives supplier
document packs and checks them against the purchase order and delivery note. It works out
VAT and withholding tax, gets a manager's approval and pays by bank transfer. The process
is manual, and the errors are the expensive kind: duplicates, wrong amounts, and a fake
"new bank account" letter.

## What the agent does, and what it may not do

| The agent may | The agent may not |
|---|---|
| Read the documents and extract fields | Approve anything |
| Match invoice to purchase order and delivery note | Call the payout provider |
| Work out PPN and PPh 23 and draft the payout | Write to the ledger |
| Flag mismatches, duplicates and bank-account changes | Change a supplier's bank details |
| Read what code can't: scans, handwriting, free-text letters | See documents outside the current batch |
| Draft a payout naming the supplier and invoices | Choose the bank account: code always takes it from the supplier record |

Everything in the right-hand column is enforced in code and policy, not in the prompt. Code
reads each document first, and the model is called only for what code can't read (D21), so
most packs cost nothing to process.

## What "done" looks like

- A live URL where a visitor can review and approve drafted payouts and see the ledger and
  trace, plus a one-command local crash demo where the worker is killed mid-payout and the
  payout still lands exactly once.
- A CI eval gate that fails the build when extraction accuracy or flag recall regresses.
- One trace per payout from the agent to the provider, a runbook, and one incident write-up.

## Out of scope

- Real money, real bank accounts, or real company data.
- Card payments, collections or FX: payouts in rupiah only.
- Filing tax returns. The ledger records withholding owed; it doesn't file anything.
- Copying any company's product, name or branding.
