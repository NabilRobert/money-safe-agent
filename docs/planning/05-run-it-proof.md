# 05. Run-it proof

Building it isn't enough; the project has to show it can be run. Each item below is
committed and linked from the README by the end of slice 8.

## Tests

| Kind | What it proves | Example name |
|---|---|---|
| Ledger property tests (Hypothesis) | for any sequence of payout events, every account's entries sum to zero and no payout is posted twice | `test_any_event_sequence_keeps_ledger_balanced` |
| Database constraint tests | the database itself refuses unbalanced entries and duplicate (payout, event) rows, even when app code is bypassed | `test_unbalanced_entry_is_rejected_by_database` |
| Crash tests | killing the worker at each workflow step and restarting gives one payout and a balanced ledger | `test_crash_after_submit_resumes_without_second_payout` |
| Idempotency tests | the same approval, submit or webhook delivered 3 times has one effect | `test_duplicate_webhook_is_applied_once` |
| Ordering tests | webhooks out of order never move a payout backwards (except into REVERSED) | `test_failed_after_succeeded_is_ignored` |
| Provider contract tests | the fake bank and the Xendit client agree on shapes; recorded test-mode responses replay in CI | `test_fake_bank_matches_xendit_v3_payout_schema` |
| Tax and generator tests | each tax rule and document-format rule in [02](02-how-real-payments-work.md) | `test_ppn_is_twelve_percent_of_eleven_twelfths_dpp` |
| Permission tests | the agent can't approve, pay or change bank details; the drafter can't approve | `test_drafter_cannot_approve_own_payout` |
| Attempt tests | a retry after FAILED opens a new attempt with a new key; a second open attempt is refused | `test_retry_after_failure_uses_new_idempotency_key` |
| Bank-change tests | a change needs a recorded call-back and a second person; payouts are held 24 hours; `draft_payout` has no account field | `test_payout_held_for_24_hours_after_bank_change` |
| Duplicate tests | `INV-001` and `INV001` match; the same amount within 30 days is flagged | `test_invoice_number_punctuation_does_not_hide_duplicate` |
| Reading-ladder tests | each step returns the fields or passes the document down | `test_clean_text_pdf_needs_no_model_call` |
| Reconciliation tests | each mismatch class is detected and classified | `test_reversal_the_books_missed_is_reported` |

Each new test is mutation-checked once: break the code, watch the test fail, restore it.

## CI eval gate

- A `ci.yml` job runs ruff, pyright strict, pytest, then `agent-eval compare` on the
  committed run files.
- The build fails on a statistically significant regression, or on any miss on the
  duplicate, wrong-total, bank-change or hidden-instruction cases.
- No API key in CI. New runs are recorded locally within the cost cap and committed.

## Tracing

- One OpenTelemetry trace per payout, following agent-observability's GenAI conventions:
  - agent run → model calls → MCP tool calls (through the gateway);
  - deterministic checks → approval;
  - workflow steps → provider request → webhook → ledger post.
- The trace id travels in the payout's `metadata` to the provider and back through the
  webhook, so the webhook span joins the same trace.
- Viewed in the Jaeger viewer from agent-observability. A screenshot of one complete trace
  goes in the README.

## Cost cap

- Code reads first and the model is the last step (D21), on gpt-5-nano by default, with
  gpt-5-mini only where nano fails the eval. Estimate: most clean packs make no model call,
  and the average is well under $0.001 a pack. Five packs are measured first (about $0.15,
  approved before the run) to replace the estimate with a real figure.
- Spend is counted per model call in a Postgres table, priced from a prices file in
  agent-eval-harness's `prices.yaml` format.
- A monthly cap is spent as a daily slice (Yosan's D65 design, re-implemented, not copied).
  When the slice is used up, the agent refuses new packs with "spending cap reached, back
  tomorrow", and payouts already approved keep running.
- The project's total live-model budget is **$2**. Each paid run is approved before it
  starts. CI and the public demo replay recorded runs, so neither spends.

## Runbook (`docs/runbook.md`)

One section per alert, each with how to notice it, what to check and what to do:

1. **Payout stuck in `submitted` or `in_flight`** past its rail's expected time (BI-FAST
   15 minutes; RTGS 2 hours, or the next business day after cut-off). Look it up at the
   provider by `reference_id`, then let the workflow continue or move it to `manual_review`.
2. **Reconciliation mismatch.** Steps for each class, e.g. for a duplicate: check provider
   transactions for the reference, open a recovery case, post a receivable, never edit the
   original entry.
3. **Webhook token failures.** Possible token rotation or a spoofing attempt. Check the
   dashboard token, then the source of the failures.
4. **Cost cap reached.** Confirm the spend is real, not a loop, then decide whether to raise
   the cap.
5. **Provider down or degraded.** Check the provider's status page. Approvals pause and
   queued payouts wait; nothing is retried with a new key.
6. **Restore from backup.** Re-run reconciliation for the gap period before restarting
   payouts.
7. **Bank-account change on hold.** A supplier's account changed, or a document asked for a
   new one. Phone the supplier on the number in the master record, never one from the
   letter or email. Only then does a second person approve the change. Payouts stay held
   for 24 hours after it.

## Incident write-up (`docs/incidents/`)

At least one real incident found while building: something that actually broke during
development or test-mode runs, written as a blameless post-mortem with the timeline,
impact, root cause, fix, the test that now guards it, and what would have caught it sooner.
Real incidents only; none is invented to fill the slot.

## Privacy note (`docs/privacy.md`)

- **Data:** synthetic data only: no real companies, people, tax IDs or bank accounts. Every
  generated page is marked "CONTOH / SINTETIS".
- **Model calls:** the model receives only the current pack's documents, and only through
  `read_document`. Tool output is
  filtered by the gateway; the audit log records tool names and arguments, never full
  document text.
- **Secrets:** the Xendit test key and webhook token live in environment variables, never
  in the repo. Live keys are refused at startup: anything not prefixed as a test key stops
  the app.
- **Real customer data:** if this were ever used with real data, Indonesia's personal data law
  (UU 27/2022) would apply. The note lists what would have to change: consent, retention,
  data-subject requests and breach notice.

## README essentials

- A layout section (which folder does what) and the one command to run it.
- How to run the crash demo locally.
- Size report per PR (code, tests, docs, generated).
