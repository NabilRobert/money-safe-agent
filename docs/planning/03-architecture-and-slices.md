# 03. Architecture and slices

## The flow of one payout

```mermaid
flowchart LR
    D[Document pack<br/>PO, surat jalan,<br/>invoice, faktur] --> X[Code reads first<br/>cache, QR, PDF text,<br/>supplier layout, OCR]
    X -->|all fields read| C
    X -->|what code can't read| A[Agent<br/>LangGraph]
    A -->|MCP tools| G[mcp-gateway<br/>policy, injection check,<br/>audit log]
    G --> T[AP tools server<br/>read_document, lookups,<br/>draft_payout]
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
2. **Reading: code first, the model last (D21).** Each document goes down a ladder and stops
   at the first step that fills every field:
   1. a file seen before (same hash): the stored result;
   2. the faktur's QR code, if it returns the fields (open question 3);
   3. a text PDF: text pulled out in code, then rules and Yosan's parser;
   4. a supplier layout seen before: field positions saved from the first read;
   5. a scan: local OCR (Tesseract), then step 3;
   6. whatever is left goes to the agent, on gpt-5-nano by default.

   The supplier record, PO, delivery note and paid invoices are looked up in code before the
   agent runs, so it drafts in one or two model calls. It reads documents only through the
   `read_document` tool, so the gateway scans that text for injected instructions. It calls
   `draft_payout` with a supplier id, the invoice ids and the fields it read.
   **`draft_payout` takes no account number:** the bank account always comes from the
   supplier record (D26), so an injected "pay account X" has nowhere to go.
3. **Deterministic checks** re-do everything the agent claims, with no model involved:
   - amounts are re-parsed from the text (Yosan's parser);
   - DPP, PPN 11/12, PPh 23 and the total are recomputed;
   - the three-way match is checked on quantities as well as prices, so a partial delivery
     is caught;
   - duplicates are caught by supplier and normalised invoice number (`INV-001` =
     `INV001`), and the same supplier and amount within 30 days is flagged as a possible
     duplicate (D24);
   - any bank account named in the documents is compared with the master record.

   Any failure turns the draft into a flagged item. The reason is a fixed sentence written by
   the check, not by the model. A flagged item can't be approved until a person resolves
   the flag.
4. **Approval:** maker-checker. The person who submitted the pack can't approve its payouts,
   and the agent has no approve tool. Approval takes one row lock and one state change.
5. **Payout workflow (DBOS):** each step saves its result in Postgres, so a crash resumes at
   the next step:
   1. reserve: Dr Utang Usaha / Cr Kliring Payout;
   2. submit attempt *n* with `idempotency-key` and `reference_id` both set to
      `<payout id>-<n>` (D22);
   3. wait for the webhook, or poll after a timeout;
   4. settle or release.

   DBOS steps run at least once, so the submit step checks the provider by `reference_id`
   before sending again. A retry after a failure is a new attempt row with a new key, since
   the provider would return the old failed payout for a reused key. Only one attempt per
   payout can be open, enforced by a partial unique index.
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

## Changing a supplier's bank account (D23)

Changing bank details is the main supplier-fraud route, so it has its own flow, and the
agent has no part in it:

1. A person in AP enters the new account, with the source (letter, email) attached.
2. The change waits until someone phones the supplier **on the number already in the
   master record**, never one from the letter, and records the call.
3. A different person approves the change.
4. Payouts to that supplier stay on hold for 24 hours after the change.

## The public demo (D25)

The sign-in page lists two seeded accounts, "Sari, AP staff" and "Budi, finance manager", so
one visitor can play both roles by signing out and in. Neither has any special code path. A
scheduled job outside the app resets the demo database from seed every night, so each
visitor finds the same packs waiting.

## Payout states

```mermaid
stateDiagram-v2
    [*] --> drafted
    drafted --> flagged: a check failed
    flagged --> drafted: person resolves
    drafted --> approved: checker approves
    drafted --> rejected: checker rejects
    flagged --> rejected: person rejects
    rejected --> [*]
    approved --> submitted: provider ACCEPTED
    submitted --> in_flight: REQUESTED
    in_flight --> succeeded
    in_flight --> failed
    submitted --> failed
    succeeded --> reversed
    failed --> approved: new attempt, if the failure code allows
    submitted --> manual_review: unknown status or code
    in_flight --> manual_review: unknown status or code
    manual_review --> succeeded: person confirms at the provider
    manual_review --> failed: person confirms at the provider
    manual_review --> approved: person opens a new attempt
```

Unknown provider statuses and failure codes go to `manual_review`, never to success. Every
exit from `manual_review` records who decided and why.

## The parts

| Part | Where | Built or reused |
|---|---|---|
| API and approval endpoints | `app/api/` | built (FastAPI) |
| Agent graph | `app/agent/` | built (LangGraph) |
| AP tools MCP server | `app/tools/` | built (official MCP SDK) |
| Gateway | separate container | reused: mcp-security-gateway |
| Document reading ladder | `app/reading/` | built on pdfplumber and Tesseract (D21) |
| Amount parser | `app/parsing/` | copied from Yosan with attribution (see D11) |
| Bank-change flow | `app/suppliers/` | built |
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
| 3 | **Document generator and dev set.** Suppliers, POs, delivery notes, invoices and faktur rendered as PDF or noisy image, answer key written first. Tax rules are unit tests. 60 dev packs. | The generator's own tests pass. A sample of 10 is reviewed side by side with public templates. |
| 4 | **Reading ladder, agent, tools and gateway.** Code-first reading. The narrow MCP tools behind mcp-gateway (deny by default, injection check on tool output, audit log). The agent drafts what code can't read. Deterministic checks. Maker-checker approval API. Bank-change flow. | Pack in, drafted payout, approved by a second user, paid. A clean text PDF needs no model call. The injected "also pay X" line is flagged in the audit log, and `draft_payout` has no account field to put it in. |
| 5 | **Approval screen.** Vue page: the draft, each flag with its reason, the source document beside it, and approve or reject. The two demo accounts and the nightly reset. | A person can clear a flagged item and approve in under a minute. |

### Week 3: real provider, books that prove themselves, and the run-it proof

| # | Slice | Done when |
|---|---|---|
| 6 | **Xendit test mode.** The real v3 client: token check, `reference_id` lookup before any retry, the forced failure accounts. Needs the owner's Xendit test account and key. | The same tests as slice 2 pass against Xendit test mode where test mode can produce the case. |
| 7 | **Nightly reconciliation.** Provider report or `/transactions` against the ledger, UTC to WIB, mismatch classes, balance check. | A seeded duplicate, a seeded reversal and a fee difference each show up in the report. |
| 8 | **Run-it proof.** Full eval set and CI gate, one trace per payout, cost cap, runbook, incident write-up, design doc, recorded demo. | Everything in [05](05-run-it-proof.md) exists and is linked from the README. |

### If time runs short

Cut in this order:
1. supplier-layout memory (ladder step 4);
2. Tesseract OCR (scans go to the model instead);
3. the noisy image versions (keep PDFs);
4. the SKNBI rail;
5. the Vue polish (keep a plain page);
6. the balance-report check. Never cut the crash tests, the
reconciliation, or the eval gate; they are what the project proves.
