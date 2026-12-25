# 03. Architecture and slices

## The flow of one payout

```mermaid
flowchart LR
    D[Document pack<br/>PO, surat jalan,<br/>invoice, faktur] --> A[Agent<br/>LangGraph]
    A -->|MCP tools| G[mcp-gateway<br/>policy, injection check,<br/>audit log]
    G --> T[AP tools server<br/>read-only lookups,<br/>draft_payout]
    T --> DB[(Postgres<br/>suppliers, documents,<br/>drafts, ledger)]
    A --> C[Deterministic checks<br/>amounts, tax maths,<br/>three-way match]
    C -->|draft or rejection| Q[Approval queue]
    H[Approver<br/>not the drafter] -->|approve| W[Payout workflow<br/>DBOS]
    Q --> H
    W -->|idempotency-key| P[Xendit test mode<br/>or fake bank]
    P -->|webhooks| WH[Webhook intake]
    WH --> W
    W --> L[Ledger<br/>double entry]
    R[Nightly reconciliation] --> L
    R -->|provider report| P
```

1. **Intake:** a document pack is stored as files plus a row per document.
2. **Agent:** it reads each document and calls tools through the gateway: look up a
   supplier, find the PO and delivery note, list this supplier's paid invoices. It then calls
   `draft_payout` with the extracted fields and its tax working.
3. **Deterministic checks** re-do everything the agent claims, with no model involved:
   - amounts are re-parsed from the text (Yosan's parser);
   - DPP, PPN 11/12, PPh 23 and the total are recomputed;
   - the three-way match is checked;
   - duplicates are caught by supplier and invoice number;
   - the supplier's bank account is compared with the master record.

   Any failure turns the draft into a flagged item with a plain-language reason. A flagged
   item can't be approved until a person resolves the flag.
4. **Approval:** maker-checker. The person who submitted the pack can't approve its payouts,
   and the agent has no approve tool. Approval takes one row lock and one state change.
5. **Payout workflow (DBOS):** each step saves its result in Postgres, so a crash resumes at
   the next step:
   1. reserve: Dr Utang Usaha / Cr Dana dalam Perjalanan;
   2. submit to the provider with `idempotency-key = payout id`;
   3. wait for the webhook, or poll after a timeout;
   4. settle or release.

   DBOS steps run at least once, so the submit step checks the provider by `reference_id`
   before sending again.
6. **Webhook intake:**
   - verifies the token with a constant-time compare;
   - stores the raw event, deduped on (provider payout id, status);
   - returns 2xx;
   - wakes the workflow.

   Moves backwards out of a final state are ignored, except SUCCEEDED → REVERSED.
7. **Ledger:** append-only journal entries. The database refuses an unbalanced entry
   (deferred constraint trigger) and a second entry for the same (payout, event).
8. **Reconciliation:** every night it pulls the provider's transactions for the previous WIB
   day and matches them on `reference_id`. It writes one row per mismatch, classified as in
   [02](02-how-real-payments-work.md#7-what-goes-wrong-in-reconciliation).

## Payout states

```mermaid
stateDiagram-v2
    [*] --> drafted
    drafted --> flagged: a check failed
    flagged --> drafted: person resolves
    drafted --> approved: checker approves
    approved --> submitted: provider ACCEPTED
    submitted --> in_flight: REQUESTED
    in_flight --> succeeded
    in_flight --> failed
    submitted --> failed
    succeeded --> reversed
    failed --> approved: retry allowed by failure code
    submitted --> manual_review: unknown status or code
    in_flight --> manual_review: unknown status or code
```

Unknown provider statuses and failure codes go to `manual_review`, never to success.

## The parts

| Part | Where | Built or reused |
|---|---|---|
| API and approval endpoints | `app/api/` | built (FastAPI) |
| Agent graph | `app/agent/` | built (LangGraph) |
| AP tools MCP server | `app/tools/` | built (official MCP SDK) |
| Gateway | separate container | reused: mcp-security-gateway |
| Amount parser | `app/parsing/` | copied from Yosan with attribution (see D11) |
| Tax and three-way match | `app/checks/` | built |
| Payout workflow | `app/payouts/` | built on DBOS |
| Provider clients | `app/providers/xendit.py`, `fake.py` | built |
| Fake bank | `fakebank/` | built (FastAPI) |
| Ledger | `app/ledger/` + migrations | built (SQLAlchemy 2, Alembic) |
| Reconciliation | `app/reconcile/` | built |
| Approval screen | `web/` | built (Vue 3) |
| Document generator | `datagen/` | built on Faker, WeasyPrint, Augraphy |
| Evals | `evals/` suite | reused: agent-eval-harness |
| Tracing | OpenTelemetry + Jaeger | reused: agent-observability conventions and viewer |

## Slices: three weeks, deployed first

Each slice ends merged, deployed and green in CI. Sizes are a guide: about 2 days per slice.

### Week 1: money moves correctly without any AI

| # | Slice | Done when |
|---|---|---|
| 1 | **Deployed skeleton.** FastAPI, Postgres, Alembic, CI (ruff, pyright strict, pytest). Ledger tables with the balance and uniqueness constraints. A hand-entered approved payout runs through a DBOS workflow to the fake bank's happy path. Docker Compose on the shared server behind the existing reverse proxy. | Live URL. A test retries the same payout 3 times and the ledger shows one entry. A test inserts an unbalanced entry and the database refuses it. |
| 2 | **Fake bank that fails like the real one.** Xendit v3 request, response and webhook shapes, plus failure modes chosen per request: timeout after accept, 500, late webhooks, duplicates, out-of-order delivery, REVERSED after SUCCEEDED, name mismatch, RTGS cut-off, holiday queue. Webhook intake and the payout state machine. | A crash test kills the worker between "submitted" and "settled", restarts it, and the ledger balances with exactly one payout. Every failure mode has a test. |

### Week 2: the agent drafts, people approve

| # | Slice | Done when |
|---|---|---|
| 3 | **Document generator and dev set.** Suppliers, POs, delivery notes, invoices and faktur rendered as PDF or noisy image, answer key written first. Tax rules are unit tests. 60 dev documents. | The generator's own tests pass. A sample of 10 is reviewed side by side with public templates. |
| 4 | **Agent, tools and gateway.** The narrow MCP tools behind mcp-gateway (deny by default, injection check on tool output, audit log). The agent drafts payouts. Deterministic checks. Maker-checker approval API. | Pack in, drafted payout, approved by a second user, paid. The injected "also pay X" line is blocked and shows in the audit log. |
| 5 | **Approval screen.** Vue page: the draft, each flag with its reason, the source document beside it, and approve or reject. | A person can clear a flagged item and approve in under a minute. |

### Week 3: real provider, books that prove themselves, and the run-it proof

| # | Slice | Done when |
|---|---|---|
| 6 | **Xendit test mode.** The real v3 client: token check, `reference_id` lookup before any retry, the forced failure accounts. Needs the owner's Xendit test account and key. | The same tests as slice 2 pass against Xendit test mode where test mode can produce the case. |
| 7 | **Nightly reconciliation.** Provider report or `/transactions` against the ledger, UTC to WIB, mismatch classes, balance check. | A seeded duplicate, a seeded reversal and a fee difference each show up in the report. |
| 8 | **Run-it proof.** Full eval set and CI gate, one trace per payout, cost cap, runbook, incident write-up, design doc, recorded demo. | Everything in [05](05-run-it-proof.md) exists and is linked from the README. |

### If time runs short

Cut in this order: the noisy image versions (keep PDFs), the SKNBI rail, the Vue polish
(keep a plain page), and the balance-report check. Never cut the crash tests, the
reconciliation, or the eval gate; they are what the project proves.
