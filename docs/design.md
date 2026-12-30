# Design: an AI agent drafts supplier payouts, and code keeps the money right

Written from what is built, following the outline in
[planning/06](planning/06-design-doc-outline.md). Each number is a measurement with its
source; anything not yet measured says so. **No model has been called yet:** every test
and eval run uses code alone or a scripted stand-in for the model (D18).

## 1. Context and goal

An accounts-payable team at a small Indonesian business gets supplier packs (purchase
order, *surat jalan*, invoice, *faktur pajak*), checks them against its own records and
pays the supplier. An AI agent can read the documents that code can't, but once its
output can move money, three questions come up: who approves, what happens when a step
fails halfway, and how the books prove nothing was paid twice
([planning/01](planning/01-problem.md)).

**The one claim:** no payout is paid twice, lost or booked wrong, under any failure the
fake bank can produce or Xendit's test mode shows.

**Non-goals:** real money, foreign exchange, cards, tax filing.

The research behind the choices, and where none exists, is in
[planning/09](planning/09-related-research.md). It has no study of Indonesian supplier
documents, payout webhooks, reconciliation, or an agent drafting payouts under
maker-checker, so the tests and the eval set here are the evidence.

## 2. Design at a glance

```mermaid
flowchart LR
    P[Supplier pack] --> R[Code reads first:<br/>PDF text, then OCR]
    R -->|what code can't read| A[Agent]
    A -->|six tools| G[mcp-security-gateway]
    G --> T[AP tools]
    R --> C[Checks in code:<br/>amounts, tax, match,<br/>duplicates]
    T --> C
    C --> Q[Approval screen]
    Q -->|a second person| W[Payout workflow, DBOS]
    W -->|reference_id as<br/>idempotency key| X[Xendit or fake bank]
    X -->|webhook| W
    W --> L[Double-entry ledger]
    N[Nightly reconciliation] --> L
    N --> X
```

The payout's states are in [planning/03](planning/03-architecture-and-slices.md#payout-states)
and in code at `app/payouts/states.py: TRANSITIONS`, each move with who may make it. A
provider status or code the app doesn't know goes to `manual_review`, never to success.
Only a person takes a payout out of `manual_review` (D35).

Where the model may act:

| Step | Model | Code | Person |
|---|---|---|---|
| Read a document | only what code couldn't read (D21) | PDF text, then Tesseract | sees the page beside the draft |
| Every amount, tax figure and the three-way match | proposes | recomputes; its answer stands | |
| Bank account | never names one (D26) | always the supplier record | changes it in its own flow (D23) |
| Flags (duplicate, mismatch, injected text) | | raises them | clears each with a note |
| Approve | no tool for it | refuses the drafter (D19) | decides |
| Pay, retry, settle, reverse | no tool for it | the workflow and state machine | reviews `manual_review` |

## 3. Key trade-offs

| Decision | Chosen | Given up | Why it's acceptable here |
|---|---|---|---|
| Workflow engine | DBOS, a library with its state in Postgres (D6) | Temporal's server and UI | One small server; workflow state sits beside the ledger |
| Step semantics | at-least-once steps plus our own idempotency | exactly-once side effects, which no engine gives for an outside API | a `reference_id` lookup before each send, and the same value as the idempotency key (Stonebraker et al.; Helland) |
| Provider outages | waited out inside the workflow, durably, for up to 4 days (D34) | DBOS's step retries, and a sweeper that forks failed workflows | an errored workflow can't be resumed, and a recorded `httpx` error can't be replayed (§4) |
| Ledger | built in Postgres with database constraints | TigerBeetle's or Formance's features | the ledger is what the project shows; volumes are small |
| When to book | a clearing account, Kliring Payout (D20) | posting on create | posting on create books failed payouts as paid |
| Agent drafts, code decides | every number re-checked in code | letting the model's output stand | models write entries that don't add up (FinBalance) and misread fields (Berghaus et al.) |
| Reading | code first, the model last (D21) | one model call per pack | 216 of 280 eval packs are drafted with no model call |
| Bank account source | the supplier record only (D26) | letting the draft name one | injected text can take over a model (Greshake et al.); security sits outside it (CaMeL) |
| The checker | a person (D19) | a second model | an AI checker failed with an AI maker 52% of the time on the same model (Elmasry, preprint) |
| Retries | a new attempt with a new key (D22) | reusing the payout's key | the provider returns the old failed payout for a reused key |
| Webhook trust | Xendit's static token, compared in constant time; the status re-read from the provider | request signatures | Xendit offers none; a forged event can't settle anything, and every night is reconciled |
| Test data | generated packs with a written answer key (D15, D27) | real invoices | no public set exists, and real ones hold personal data |

## 4. Failure analysis

Each row is a test that pays a real workflow against the fake bank, unless it says
otherwise. All are in `tests/test_failure_modes.py` unless named.

| Failure | What the system does | Test |
|---|---|---|
| Timeout after the provider accepted | asks again, finds the payout by `reference_id`, doesn't resend | `test_timeout_after_accept_sends_the_payout_once` |
| 500 on send | asks again; sends once | `test_server_error_is_retried_and_paid_once` |
| Provider down past the old one-minute retries | waits it out, then pays once; ledger balanced | `test_an_outage_past_the_step_retries_is_waited_out_and_paid_once` |
| Provider down past the wait budget | `manual_review`, unsent, money still reserved | `test_an_outage_past_the_wait_budget_goes_to_manual_review_unsent` |
| Provider refuses the send (4xx) | `manual_review` at once, unsent | `test_a_refused_send_goes_to_manual_review_without_waiting` |
| Same payout queued three times at once | one send, one posting per event | `test_payout_workflow.py: test_same_payout_retried_three_times_posts_once` |
| Worker killed (SIGKILL) while `submitted` | a new worker carries on and pays once | `test_crash_recovery.py: test_worker_killed_between_submitted_and_settled_pays_once` |
| Late, duplicate or out-of-order webhooks | status re-read from the provider; backward moves ignored | `test_late_webhook_…`, `test_duplicate_webhook_…`, `test_out_of_order_webhooks_…` |
| REVERSED after SUCCEEDED | posts the reversal, even days later | `test_reversal_after_success_posts_the_reversal` |
| Account-name mismatch | released, never retried | `test_account_name_mismatch_fails_without_retry` |
| TEMPORARY_TRANSFER_ERROR | a new attempt with a new key | `test_temporary_error_is_retried_as_a_new_attempt` |
| RTGS after the 14:00 WIB cut-off, or a holiday | keeps waiting, then settles | `test_rtgs_payout_after_cutoff_…`, `test_rtgs_payout_on_a_holiday_…` |
| Unknown status or code | `manual_review` with the reason | `test_unknown_status_goes_to_manual_review` |
| No final status after 4 days | `manual_review` | `test_payout_stuck_past_the_wait_budget_goes_to_manual_review` |
| A person settles `manual_review` | succeeded posts `settled`, failed and retry post `released`; once only | `test_reviews.py` (10 tests) |
| Paid twice, a missed reversal, a fee or amount difference, money out we never sent | one mismatch row each, every night | `test_reconcile_matching.py`, `test_reconciliation.py` |

**What the database refuses on its own,** whatever the code does: an unbalanced journal
entry (a deferred constraint trigger), a second entry for the same payout, attempt and
event, a second open or succeeded attempt per payout, and a payout approved by its
drafter (`migrations/versions/0001_…`, `0004_…`).

**Found while building (D34).** DBOS's own recovery doesn't cover a workflow that ended
in an error: `dbos workflow resume` skips `ERROR` workflows (DBOS 3.9.0). Catching
DBOS's "out of step retries" error doesn't help either. DBOS pickles a step's error to
raise it again on replay, and `httpx.HTTPStatusError` fails to unpickle: `__init__()
missing 2 required keyword-only arguments: 'request' and 'response'`. So the provider
steps return the trouble as a value, and the workflow decides to wait or stop. An error
that isn't the provider's, such as a bug, can still end a workflow in `ERROR`; the
[runbook](runbook.md#5-the-provider-is-down-or-degraded) says how to find one.

**Xendit's test mode, seen on 2026-12-27:** payouts to BCA stayed `ROUTING` for about
three hours while BNI's settled in minutes, and the documented failure accounts took
about three hours to fail ([incident](incidents/2026-12-27-test-mode-disruption.md)).
No payout was wrong; the lesson was about reading an outage as a fact about test mode.

## 5. What breaks at 10x load

**Not measured.** No load test has been run; this section is reasoning. The design is
sized for a few hundred payouts a day.

| What breaks first | Why | Fix |
|---|---|---|
| Hot ledger accounts | every payout writes Kliring Payout and Saldo Provider | no running balance is kept today: entry lines are only inserted, so payouts don't lock a shared row; shard into sub-accounts if reads get slow |
| Model rate limits and cost at month end | packs arrive in bursts | most packs need no model call (D21); queue the rest with a concurrency limit |
| Webhook bursts | providers retry, so an outage comes back as a wave | intake only stores and acknowledges; DBOS queues set the processing concurrency |
| Long outages | thousands of payouts waiting at once | each wait is a sleeping DBOS workflow, a row in Postgres, not a thread |
| Reconciliation runtime | one nightly pull, 50 transactions a page | pull by hour; Xendit's 92-day window limits backfills |
| One Postgres | ledger, workflows and app share it | a read replica for reconciliation, then a separate database for DBOS |
| Approvals | people, not machines | batch approval of clean, low-value payouts under a rule |

## 6. Security

**The agent's permissions.** It reaches data only through
[mcp-security-gateway](https://github.com/NabilRobert/mcp-security-gateway), deny by
default, with six tools allowed (`ops/gateway/gateway.example.yaml`):

| Tool | Reads or writes | What it can't do |
|---|---|---|
| `read_document` | the text of a document in the pack | read another pack's files |
| `get_supplier`, `find_purchase_order`, `find_delivery_note`, `list_paid_invoices` | reads | change anything |
| `draft_payout` | writes one draft | name a bank account (D26), approve or pay |

`tests/test_gateway.py: test_the_shipped_policy_allows_exactly_the_servers_tools` fails
the build if the policy and the server drift apart.

**Injected instructions.** The gateway scans every document's text with the same rules
as the app's own check (`app/checks/instruction_rules.yaml`), fences flagged text for
the model, and logs the match. Eval case 14 hides a "pay this other account" line in a
pack, modelled on AgentDojo's banking cases. `tests/test_agent.py:
test_a_model_that_obeys_the_injected_line_cannot_name_the_account` scripts a model that
obeys it: the draft still goes to the account on file, flagged.

**Only a test key starts the app.** Settings refuse any provider key that doesn't start
with `xnd_development_`, a live one among them (`app/settings.py`, D36), without printing
it (`tests/test_settings.py`).

**The audit log** (the gateway's, hash-chained) holds each call's tool, caller and
arguments, with secrets redacted, and each scan's outcome. It never holds a tool's
output, so no document text ([privacy note](privacy.md#what-the-audit-log-keeps)).

**Maker-checker everywhere money moves:** the drafter can't approve (D19, also a
database constraint), can't review their own payout in `manual_review` (D35), and a bank
account change needs a call-back on the number on file, a second person and a 24-hour
hold (D23).

## 7. Operations

- **Runbook:** [runbook.md](runbook.md): a stuck payout and how to take it out of
  `manual_review`, a reconciliation mismatch, webhook token failures, the cost cap
  reached, a provider outage, a restore, and a bank-account change on hold.
- **Cost cap:** $2 a month by default (`MODEL_MONTHLY_BUDGET_USD`), spent as a daily
  slice and checked before a pack's first model call (D14, `app/spend/`). The project's
  whole live budget is $2 (D18). **Spend so far: $0, since no model has been called.**
- **Tracing:** one OpenTelemetry trace per payout, from intake to the last webhook
  ([guide](guide.md#one-trace-per-payout)).
- **Not built:** backups and alerts. The runbook marks the steps that need them.

## 8. Results

| What | Measured | Source |
|---|---|---|
| Eval, code alone | 207 of 280 packs right; **0 paid wrongly**; every miss was held for a person or left for the agent | `evals/runs/code-latest` |
| Text PDFs (cases 1-2, 6-8, 10-14) | 200 of 200 right | same run |
| Scans, photos, handwriting (cases 3-5, 9) | 7 of 80 right; OCR noise holds them | same run |
| Packs drafted with no model call | 216 of 280 (77%) | same run |
| The gate catches a broken safety check | duplicate check off: the suite-wide score drops only 1.8 points, but the safety rule fails the build on 8 duplicates | `evals/runs/proof-no-duplicate-check` (D12) |
| Test-mode fee | Rp2.500 plus Rp275 VAT per settled payout | Xendit test mode, D33 |

**Not measured yet:** the model's reading accuracy, its cost per pack, the agent's share
of the 280, latency, and anything under load. They come with the first approved paid
run (D18), which also runs the model path three times, since agents follow written
policy unreliably across repeated runs (τ-bench, APEX-Accounting).

## 9. What's next

- **Listed follow-ups:** backups; a receivable account for money to recover from a
  supplier (runbook §2); a pack check on `read_document`; a stricter test-key rule (05).
- **The first paid model run**, approved first (D18), to fill in §8.
- **Review on the approval screen:** a view of payouts in `manual_review` with the
  open attempt's reference; today it is API only (D35).
- **More providers:** Midtrans or Flip behind the same client interface.
- **Payment rails:** SNAP-style bank APIs (BI's open-API standard).
- **Supplier data:** an account-name inquiry before approval.
- **Tax:** withholding slips (BPPU) and the monthly deposit.
- **Approval limits:** a second approver above a threshold.
- **Workflow engine:** a Temporal version, if a target team runs Temporal.

## References

As checked in [planning/09](planning/09-related-research.md), where each has its link:
FinBalance (Tumpati et al., 2026, preprint); Berghaus et al. (2025, preprint); Greshake
et al. (AISec 2023); CaMeL (Debenedetti et al., IEEE SaTML 2026); Elmasry (2026,
preprint); Parasuraman & Manzey (Human Factors 2010); Stonebraker et al. (CIDR 2026);
Helland (ACM Queue 2012); τ-bench (Yao et al., 2024, preprint); AgentDojo (Debenedetti
et al., NeurIPS 2024); APEX-Accounting (Benchek et al., 2026, preprint); Sagas
(Garcia-Molina & Salem, SIGMOD 1987).
