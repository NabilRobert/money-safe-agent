# Guide: how one payout moves through the code

This guide follows one real payout from the command line to the ledger. It is kept in
step with the code: a change that makes it wrong updates it in the same PR. Every
endpoint, its caller and auth, and the slice that brings it, is in [api.md](api.md).

There is no AI yet. A person enters an approved payout by hand; later slices add the
agent that drafts it and the screen where a second person approves it. Slice 2 made the
fake bank fail the way the real provider does, and the payout state machine that copes.
Slice 3 made the synthetic supplier documents the agent will read; how a pack is made has
its own guide, [generator.md](generator.md).

## The flow of one payout

```mermaid
sequenceDiagram
    actor Ops as Person at the CLI
    participant CLI as app/cli.py
    participant DB as Postgres
    participant W as Worker (DBOS)
    participant Bank as Fake bank
    participant API as API (webhook)
    Ops->>CLI: money-safe create-payout ... --drafted-by sari --approved-by budi
    CLI->>DB: insert payout, status approved
    CLI->>DB: enqueue workflow payout-<id> (DBOS queue)
    W->>DB: 1. open attempt 1 + post "reserved"
    W->>Bank: 2. GET /transactions?reference_id=<id>-1
    Bank-->>W: none yet
    W->>Bank: POST /v3/payouts, idempotency-key <id>-1
    Bank-->>W: ACCEPTED, po-...
    W->>DB: note po-..., status submitted
    loop 3. while submitted or in_flight
        W->>Bank: GET /v3/payouts/po-...
        W->>DB: apply the status through the state machine
        W->>W: DBOS.recv: wait for a wake-up, or the poll interval
    end
    Bank->>API: webhook v3_payout.succeeded
    API->>DB: store raw event once, reply 200
    API->>DB: queue workflow provider-event-<event id>
    W->>Bank: GET /v3/payouts/po-... (provider-event workflow)
    W->>DB: 4. post "settled", close attempt, status succeeded
    W->>W: wake payout-<id> (DBOS message)
```

1. **Enter the payout.** `app/cli.py: create_payout` builds a `HandEnteredPayout` and
   calls `app/payouts/hand_entry.py: insert_approved_payout`. The row is written with
   status `approved`, a drafter and an approver. The database refuses it if they are the
   same person (the `maker_checker` constraint, D19).
2. **Queue it.** `app/payouts/dbos_client.py: enqueue_payout` puts the workflow `pay_payout` on DBOS's
   `payouts` queue, which lives in Postgres. The workflow id is `payout-<payout id>`, so
   queueing the same payout twice runs it once.
3. **The worker picks it up.** `money-safe worker` runs `app/worker.py: run_worker`,
   which launches DBOS and listens on the queue. It runs
   `app/payouts/workflow.py: pay_payout`, four steps:
   1. **Open an attempt and reserve.** `open_attempt_step` calls
      `app/payouts/attempts.py: open_attempt`. It locks the payout row, then either returns
      the open attempt or opens attempt *n* + 1, and posts the `reserved` entry
      (Dr Utang Usaha / Cr Kliring Payout) through
      `app/ledger/posting.py: post_payout_entry`, in one transaction. The attempt's
      `reference_id` is `<payout id>-<n>`, computed by the database (D22).
   2. **Submit.** `submit_attempt_step` asks the provider whether it already has a payout
      with this `reference_id` (`app/providers/xendit.py: XenditClient.find_payout_id`).
      Only if not does it send `POST /v3/payouts` with the same value as the
      `idempotency-key`. Then `attempts.py: record_acceptance` stores the provider's id
      and marks the payout `submitted`.
   3. **Wait and apply.** `wait_for_outcome` runs `check_attempt_step` while the payout
      is `submitted` or `in_flight`. That step reads the payout at the provider, turns its
      status and failure code into an outcome (`app/payouts/outcomes.py: classify`), and
      applies it (`app/payouts/progress.py: apply_provider_outcome`, next step). Between
      checks it waits in `DBOS.recv` for a wake-up message or the poll interval, which
      doubles from `PAYOUT_POLL_INTERVAL_SECONDS` up to `PAYOUT_MAX_POLL_INTERVAL_SECONDS`.
      A payout still waiting after `PAYOUT_MAX_WAIT_SECONDS` (four days: an RTGS payout
      queued over a long weekend) goes to `manual_review`. The status always comes from
      the provider, never from a webhook's body.
   4. **Settle, release or reverse.** `apply_provider_outcome` locks the payout and makes
      only the moves `app/payouts/states.py: TRANSITIONS` allows:
      - REQUESTED moves it to `in_flight`;
      - SUCCEEDED posts `settled` (Dr Kliring Payout / Cr Saldo Provider);
      - FAILED posts `released` (Dr Kliring Payout / Cr Utang Usaha). If the code is
        TEMPORARY_TRANSFER_ERROR or INSUFFICIENT_BALANCE and attempts are left
        (`PAYOUT_MAX_ATTEMPTS`), the payout goes back to `approved`;
      - REVERSED after SUCCEEDED posts `reversed` (Dr Saldo Provider / Cr Utang Usaha);
      - an unknown status or failure code moves it to `manual_review`, with the reason in
        `review_reason`. Nothing unknown ever counts as success.

      Anything else, such as FAILED arriving after SUCCEEDED, is ignored.
   5. **Retry.** `pay_payout` sees `approved`, waits `PAYOUT_RETRY_DELAY_SECONDS` (Xendit
      says 1-3 hours) in `DBOS.sleep`, and goes back to step 1: attempt *n* + 1 gets a new
      `reference_id` and a new idempotency key (D22).
4. **The webhook.** When the payout's status changes, the fake bank POSTs an event such as
   `v3_payout.succeeded` to `/webhooks/xendit/payouts` (`app/api/routes/webhooks.py:
   receive_payout_event`). It checks `x-callback-token` in constant time
   (`app/providers/webhooks.py: is_valid_callback_token`), stores the raw body once per
   (provider payout id, status) (`store_event`), replies 200, and only then queues the
   provider-event workflow (`dbos_client.py: enqueue_provider_event`). That workflow
   (`app/payouts/event_workflow.py: apply_provider_event`) runs the same
   `check_attempt_step` for the attempt the event names, then wakes the payout workflow
   if it is still waiting. This is how a reversal that arrives days after the payout
   workflow ended still reaches the ledger.
5. **Look at it.** `GET /v1/payouts/{id}` (`app/api/routes/payouts.py`, logic in
   `app/payouts/service.py: read_payout`) shows the payout, its attempts and its ledger
   entries. `GET /v1/ledger/entries?payout_id=` (`app/ledger/service.py: list_entries`)
   shows the entries alone.

### Why a step can run twice, and why that is safe

DBOS saves each step's result after the step finishes. If the worker dies after a step
did its work but before DBOS saved the result, the step runs again on restart ("at least
once"). So every step is written to be repeated:

| Step | What a second run finds | What it does |
|---|---|---|
| open attempt | the open attempt | returns it; posts nothing |
| submit | the payout at the provider, by `reference_id` | doesn't send again |
| check and apply | a move already made, or an event already posted | the state machine finds no move; the ledger's unique key posts nothing |

The database constraints are the backstop if this code is ever wrong; see below.
`tests/test_payout_workflow.py: test_same_payout_retried_three_times_posts_once` runs
three workflows for one payout at the same time and checks for one posting per event and
one payout at the bank. `tests/test_crash_recovery.py` kills a real worker process with
SIGKILL while the payout is `submitted`, starts a new one, and checks the same thing;
`ops/crash-demo.sh` does it on the compose stack.

### How each provider failure is handled

The fake bank produces each one on demand (`fakebank/scenarios.py`), and
`tests/test_failure_modes.py` pays a payout through each:

| Failure (02, §5 and §7) | What the app does |
|---|---|
| Timeout after the provider accepted | the submit step retries, finds the payout by `reference_id`, doesn't send again |
| 500 from the provider | the submit step retries; nothing was accepted, so it sends once |
| Late webhook | polling settles the payout first; the late event finds nothing to change |
| Duplicate webhooks | stored once per (provider payout id, status), applied once |
| Webhooks out of order | the status is read from the provider, and backward moves are ignored |
| REVERSED after SUCCEEDED | the provider-event workflow posts the reversal |
| Account-name mismatch | released, never retried |
| RTGS after the 14:00 WIB cut-off, or a holiday | the workflow keeps waiting, with backoff, until it settles |
| An unknown status or failure code | `manual_review`, with the reason |

### What the database refuses on its own

The first migration (`migrations/versions/0001_ledger_and_payouts.py`) puts these rules
in Postgres, so they hold even if app code is bypassed:

- **an unbalanced entry:** a deferred constraint trigger checks at commit that each
  entry has at least two lines and that debits equal credits;
- **a second posting** for the same (payout, attempt, event): a unique key;
- **editing the books:** UPDATE, DELETE and TRUNCATE on entries and lines raise an
  error, so a correction is always a new entry;
- **a second open attempt**, and **a second succeeded attempt**, for one payout: partial
  unique indexes;
- **a payout approved by its drafter:** a check constraint;
- **an unknown attempt status or ledger event:** check constraints, widened for
  reversals by `0003_reversals_and_review.py`.

A database superuser can still switch triggers off; the app's login should never be one.

## Glossary

| Term | Meaning | In the code |
|---|---|---|
| Payout | One approved amount owed to one supplier | `app/payouts/tables.py: Payout` |
| Attempt | One try at sending a payout to the provider; a retry after failure is a new attempt | `PayoutAttempt` |
| `reference_id` | Our name for an attempt at the provider: `<payout id>-<attempt number>` | computed column on `payout_attempts` |
| Idempotency key | A header telling the provider "this is the same request as before"; here it equals the `reference_id` | `XenditClient.create_payout` |
| Maker-checker | The person who drafts a payout can't approve it (D19) | `maker_checker` constraint |
| Double entry | Every entry has debits and credits that add up to the same amount | `app/ledger/` |
| Journal entry | One event in the books, made of two or more lines | `JournalEntry`, `EntryLine` |
| Utang Usaha | Accounts payable: what we owe suppliers | `AccountCode.UTANG_USAHA` |
| Kliring Payout | Clearing account: money sent to the provider, result not yet known (D20) | `AccountCode.KLIRING_PAYOUT` |
| Saldo Provider | Our balance held at the payout provider | `AccountCode.SALDO_PROVIDER` |
| Reserve, settle, release, reverse | The ledger events of an attempt: sent, succeeded, failed, returned by the bank after success | `post_payout_entry`, `EVENT_ACCOUNTS` |
| State machine | The payout states and the only moves allowed between them, each with who may make it | `app/payouts/states.py: TRANSITIONS` |
| Outcome | What one provider status (and failure code) means: waiting, in flight, succeeded, failed, reversed, manual review | `app/payouts/outcomes.py: classify` |
| Retryable failure | A failure code Xendit says to retry later: TEMPORARY_TRANSFER_ERROR, INSUFFICIENT_BALANCE | `RETRYABLE_CODES` |
| Manual review | The state for "a person must check this at the provider"; only a person moves a payout out of it | `send_to_manual_review` |
| Reversal | The bank returns money it had credited (a dormant or wrong account); SUCCEEDED becomes REVERSED | `_reverse` in `progress.py` |
| Backward move | News older than what is already applied, such as FAILED after SUCCEEDED; ignored | `can_move` |
| RTGS cut-off | Bank Indonesia's RTGS takes customer transfers until 14:00 WIB at Xendit, on business days only; Xendit uses it above Rp250 juta | `fakebank/timeline.py` |
| Scenario | How the fake bank should misbehave for payouts to one account | `fakebank/scenarios.py` |
| Provider-event workflow | The workflow a stored webhook queues: check the attempt at the provider, apply, wake | `app/payouts/event_workflow.py` |
| Workflow version | The version DBOS stamps on a started workflow; only a worker of the same version resumes it | `WORKFLOW_VERSION` |
| Draining | Letting started workflows finish before a version bump | `money-safe pending-workflows` |
| Deferred constraint trigger | A database check that runs at commit, not at each insert, so an entry's lines can be written one by one | first migration |
| DBOS | The durable workflow library (D6): saves each step's result in Postgres so a crash resumes | `app/payouts/workflow.py` |
| Workflow, step | A workflow is the whole payout; a step is one part whose result DBOS saves | `@DBOS.workflow`, `@DBOS.step` |
| At least once | A step may run again after a crash, so it must be safe to repeat | see the table above |
| Durable sleep | `DBOS.sleep`: a wait that survives a restart | `pay_payout` |
| Fake bank | A small app that speaks Xendit's v3 payout API, for tests and the demo (D9) | `fakebank/` |
| Xendit v3 | The payout provider's API: `POST /v3/payouts`, `GET /v3/payouts/{id}`, `GET /transactions` | `app/providers/` |
| Webhook | The provider calling us when a payout's status changes | `app/api/routes/webhooks.py` |
| Callback token | The shared secret in the `x-callback-token` header that proves a webhook came from the provider | `PROVIDER_CALLBACK_TOKEN` |
| Constant-time compare | Comparing secrets so the time taken doesn't reveal how much matched | `is_valid_callback_token` |
| Wake-up message | A DBOS message (`DBOS.send` / `DBOS.recv`) that ends a workflow's wait early | `PROVIDER_EVENT_TOPIC` |
| Problem response | An error body in `application/problem+json`: title, status, and a detail saying what to do | `app/api/problems.py` |
| Route, service | A route file only reads the request and calls a service function, which holds the logic | `app/api/routes/`, `*/service.py` |

## Where to change things

- **A journal rule** (which accounts an event debits and credits):
  `app/ledger/posting.py: EVENT_ACCOUNTS`. A new event also needs a migration that
  widens the `known_event` check.
- **A new account:** `AccountCode` in `app/ledger/tables.py`, plus a migration that
  inserts its row.
- **A payout state:** `PayoutStatus` in `app/payouts/tables.py`, plus a migration for the
  `known_status` check, plus its moves in `app/payouts/states.py: TRANSITIONS`.
- **An allowed move:** `TRANSITIONS` in `app/payouts/states.py`.
- **What a provider status or failure code means:** `KIND_BY_STATUS`, `RETRYABLE_CODES`
  and `FINAL_CODES` in `app/payouts/outcomes.py`. Anything not listed goes to
  `manual_review`.
- **A workflow step:** `app/payouts/workflow.py`. Make it safe to run twice, and add a
  test that runs it twice.
- **Polling and retries:** `PAYOUT_POLL_INTERVAL_SECONDS`,
  `PAYOUT_MAX_POLL_INTERVAL_SECONDS`, `PAYOUT_MAX_WAIT_SECONDS`, `PAYOUT_MAX_ATTEMPTS`,
  `PAYOUT_RETRY_DELAY_SECONDS` and `PROVIDER_TIMEOUT_SECONDS` in `.env`; defaults and
  where they come from in `app/settings.py`.
- **The provider request shape:** `app/providers/xendit_schemas.py`. The client and the
  fake bank both use it.
- **How fast the fake bank settles:** `FAKEBANK_SETTLE_AFTER_SECONDS`; the other
  `FAKEBANK_*` timings and the RTGS holidays are in `fakebank/app.py: FakeBankSettings`.
- **A new fake-bank failure mode:** a field on `Scenario` in `fakebank/scenarios.py`, its
  effect in `fakebank/timeline.py` or `fakebank/app.py`, and a test in
  `tests/test_failure_modes.py`.
- **A workflow's steps:** bump `WORKFLOW_VERSION` and drain first (docs/deploy.md).
- **A new endpoint:** a thin route in `app/api/routes/`, logic in the area's service
  module, and its row in [api.md](api.md). Errors raise `ProblemError`.
- **The webhook token:** `PROVIDER_CALLBACK_TOKEN` (the fake bank sends the same value as
  `FAKEBANK_CALLBACK_TOKEN`).
- **A database rule:** a new Alembic migration in `migrations/versions/`; never edit an
  applied one. `alembic check` in CI catches table classes that drift from migrations.

## Traps found while building

- **Xendit v3 has no "find payout by reference" call.** The submit step looks the
  reference up through the transactions API (`GET /transactions?reference_id=`). Whether
  a v3 payout shows up there with its reference is not documented; slice 6 checks it in
  test mode, and the fake bank assumes it does.
- **A counter id would reuse references.** Payout ids are UUIDs because a demo reset
  would restart a counter, and the provider would match a new payout to an old one.
- **DBOS recovers only its own code version.** By default DBOS names each build by a
  hash of the workflow code and resumes unfinished workflows only for the same hash, so
  any deploy would strand a payout mid-flight. The version is pinned instead
  (`WORKFLOW_VERSION`, passed as DBOS's `application_version` in `app/worker.py:
  dbos_config`) and bumped only when the steps change, after draining. Workflows queued
  but not yet started carry no version, so any worker may start them.
- **Sending to a workflow that doesn't exist is an error.** `DBOS.send` to an unknown id
  raises, so the provider-event workflow checks `DBOS.get_workflow_status` first (a payout
  run under another id, as in some tests, has no `payout-<id>` workflow).
- **A provider response can carry a status nobody listed.** The response models keep
  `status` and `failure_code` as plain strings, so an unknown value reaches
  `classify` and `manual_review` instead of failing to parse and crashing the step.
- **Cancelling doesn't interrupt a wait.** `DBOS.cancel_workflow` stops a workflow at its
  next step; one blocked in `DBOS.recv` keeps waiting until the timeout. To end a wait
  now, send it the wake-up message (the wake-up test does this in its clean-up).
- **Steps use their own transactions, not DBOS datasource transactions.** DBOS 3.9 can
  record a database step's result in the same transaction (`SQLAlchemyDatasource`), but
  making one connects to the database when the module is imported. Here each step is
  idempotent on its own, so correctness rests on the database's constraints, not on DBOS's
  bookkeeping.
