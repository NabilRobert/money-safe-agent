# Guide: how one payout moves through the code

This guide follows one real payout from an uploaded pack to the ledger, then the nightly
check of the ledger against the provider. It is kept in
step with the code: a change that makes it wrong updates it in the same PR. Every
endpoint, its caller and auth, and the slice that brings it, is in [api.md](api.md).

A person uploads a supplier's document pack. Code reads it, checks it against the
buyer's own records and drafts a payout; a second person approves it; a durable workflow
pays it and keeps the books. The AI agent reads only what code couldn't, through six narrow
tools behind a security gateway, and code checks whatever it hands back (D29). The
synthetic packs come from the generator, which has its own guide, [generator.md](generator.md).

## The flow of one pack, up to approval

```mermaid
sequenceDiagram
    actor Sari as Sari (ap_staff)
    actor Budi as Budi (approver)
    participant API as API
    participant DB as Postgres
    Sari->>API: POST /v1/sessions, then POST /v1/packs (invoice, faktur, ...)
    API->>DB: store pack + files, status received
    API-->>Sari: 202 with the pack
    API->>DB: after the response: read each file, look up records, run checks
    API->>DB: payout drafted (or flagged, with one row per flag)
    Budi->>API: POST /v1/payouts/{id}/approvals {"draft_version": 1}
    API->>DB: lock payout, check the rules, status approved + decision row
    API->>DB: enqueue workflow payout-<id> (then "The flow of one payout")
```

1. **Sign in.** `POST /v1/sessions` (`app/api/routes/sessions.py`) checks the password
   against its scrypt hash (`app/people/auth.py: sign_in`) and returns a token. Every
   other `/v1` route turns `Authorization: Bearer <token>` back into a user
   (`app/api/signed_in.py: current_user`). Only the token's SHA-256 is stored.
2. **Upload.** `POST /v1/packs` (`app/api/routes/packs.py: submit_pack`) takes one form
   field per document kind. `app/packs/intake.py: store_pack` checks there is exactly one
   invoice, and that each file really is a PDF, PNG or JPEG by its first bytes
   (`media_type_of`), then stores the pack. The reply is 202; drafting runs after it
   (`app/packs/service.py: draft_and_commit`).
3. **Read each document in code** (`app/reading/ladder.py: read_document`, D21):
   1. a file read before (same SHA-256) gets its stored reading back;
   2. a PDF with a text layer is read with pdfplumber (`app/reading/text.py: pdf_text`),
      and table cells that wrapped are joined back up from where each word sits
      (`app/reading/wrapped_cells.py: page_text`);
   3. otherwise Tesseract reads it (`ocr_text`, page mode 6), and the reading is kept
      only if its arithmetic adds up (`is_complete`).

   The text becomes fields by label patterns, in Indonesian or English
   (`app/reading/invoice_reader.py`, `other_readers.py`). A document code can't read
   fully leaves the pack `needs_agent`, and goes to the agent (next section).
4. **Look up the buyer's records** (`app/packs/records.py`): the supplier by an NPWP the
   invoice prints, else by its name; its PO and the receipt by number; the invoices
   already paid or drafted for it.
5. **Check** (`app/checks/run.py: run_checks`). Each check returns flags with a reason
   it writes itself, never document text:
   - `amounts.py`: the line arithmetic, subtotal, PPN (from `app/tax.py`), total, the
     faktur and any credit note;
   - `matching.py`: the three-way match, prices against the PO and quantities per item
     against what was received;
   - `duplicates.py`: the same invoice number, or the same amount within 30 days (D24);
   - `accounts.py`: any account other than the one on file, and text addressed to the
     system instead of a person.

   The amount to pay is the total, less any credit note and PPh 23.
6. **Draft** (`app/packs/drafting.py: write_payout`). The payout's account is copied from
   the supplier record, never from a document (D26). The submitter is its drafter. With
   any flag it is `flagged`; otherwise `drafted`.
7. **Clear flags.** `POST .../flags/{flag_id}/resolutions` records who cleared one and
   why (`app/payouts/approvals.py: resolve_flag`). Clearing the last one makes the
   payout `drafted` again, as a new draft version.
8. **Approve.** `POST .../approvals` (`approvals.py: approve`) locks the payout and refuses
   unless: the caller is an approver and didn't draft it (D19), no flag is open, the
   draft version is the one they reviewed, and the supplier's account neither changed
   since the draft nor in the last 24 hours (D23). The decision is stored as a row, with
   the `Idempotency-Key` if sent. After it commits, the route queues the payout workflow,
   and the payout follows the flow below.

**A new bank account** never comes from a pack. `app/suppliers/bank_changes.py`: someone
proposes it with its source, someone phones the supplier on the number already on file
(`record_call` refuses any other number), and an approver other than the proposer
approves it. That writes the account to the supplier and starts the 24-hour hold.

## The approval screen

The person in steps 7 and 8 above does it on one page (`web/`, Vue 3, D16, D30). It is
built into `web/dist` and served by the API itself, so it talks to `/v1` on its own origin.

```mermaid
flowchart LR
    browser[Browser] -->|GET /| screen["app/api/screen.py: ScreenFiles<br/>web/dist + security headers"]
    browser -->|"/v1 calls, Bearer token"| api[FastAPI routes]
    api --> payouts["app/payouts/service.py<br/>approvals.py"]
    api --> pages["app/packs/pages.py: page_png<br/>a page drawn as PNG"]
    pages --> browser
```

1. **Sign in** (`web/src/App.vue`, `lib/session.ts: signIn`). `POST /v1/sessions` gives a
   bearer token, kept in the tab's session storage (`lib/api.ts`); `GET /v1/me` says who
   it is and their role.
2. **The queue** (`pages/ApprovalPage.vue`, `lib/approvalPage.ts: refreshQueue`).
   `GET /v1/payouts`, kept to the ones waiting for a person (`flagged`, `drafted`), oldest
   first (`components/PayoutQueue.vue`).
3. **Open one** (`openPayout`). `GET /v1/payouts/{id}` and its pack, `GET /v1/packs/{id}`.
   The draft shows the invoice total, PPh 23 withheld, the payout, and the account on file
   (`components/PayoutDraft.vue`). The first open flag's document opens beside it
   (`lib/approvals.ts: documentForFlag`).
4. **The documents** (`components/DocumentViewer.vue`). Each page comes from
   `GET /v1/packs/{id}/documents/{doc}/pages/{n}`: the server draws it as a PNG at a fixed
   width (`app/packs/pages.py: page_png`), so the supplier's PDF never runs in the browser.
   The page is fetched with the token and shown as a blob URL.
5. **Clear a flag** (`components/FlagCard.vue`, `clearFlag`). A note is required; the
   answer is the payout with its new draft version.
6. **Decide** (`components/DecisionBar.vue`, `decide`). Approve sends the draft version
   on screen and an `Idempotency-Key` per payout, version and decision
   (`lib/approvals.ts: decisionKey`). Reject needs a reason. When approving isn't allowed,
   the bar says why (`approvalBlocker`): the API refuses the same cases. Then the queue
   reloads and the next payout opens.

## The public demo

The deployed demo has two ordinary users, Sari (AP staff) and Budi (finance manager),
and six packs waiting (D25, D31). Every night the database goes back to that state. No
code path in the app knows it is a demo.

```mermaid
flowchart LR
    accounts["DEMO_ACCOUNTS<br/>(.env, not committed)"] --> seed["docgen/demo.py: seed_demo<br/>(dev machine)"]
    accounts --> build["Dockerfile: screen stage<br/>VITE_DEMO_ACCOUNTS"]
    seed --> dump["ops/demo/demo-seed.dump"]
    dump --> reset["ops/demo/reset.sh<br/>(host cron, nightly)"]
    reset --> db[(Postgres)]
    build --> signin["components/SignInForm.vue<br/>lists the accounts"]
```

1. **The accounts** are one JSON value, `DEMO_ACCOUNTS`: username, display name, role and
   password for each. The seed creates the users from it, and the screen's build lists the
   same accounts on the sign-in page (`web/src/lib/demoAccounts.ts`). The passwords are
   public on purpose. Outside the demo it is empty, and the sign-in page shows only the
   form.
2. **The snapshot** (`ops/demo/make-snapshot.sh`, on a dev machine). It starts a
   throwaway Postgres, runs `money-safe migrate`, then `money-safe-docgen seed-demo`
   (`docgen/demo.py: seed_demo`). That adds the users, renders each case in `DEMO_CASES`,
   loads its buyer records (`docgen/seed.py: load_records`), submits it as Sari and
   drafts it (`app/packs/drafting.py: draft_pack`). The database is then dumped to
   `ops/demo/demo-seed.dump` (git-ignored) and copied to the server.
3. **The nightly reset** (`ops/demo/reset.sh`, run by host cron). It stops every service
   with a database connection, plus the fake bank, which keeps payouts in memory. It drops
   the database and restores the dump, which includes DBOS's tables, so no workflow from
   the day survives. It runs `migrate`, so an older snapshot comes up to the current
   schema, then starts the services again. Sessions go too: everyone is signed out.

## When code can't read a document: the agent

```mermaid
sequenceDiagram
    participant API as API (runner)
    participant Model as Model
    participant GW as Gateway
    participant Tools as Tools server
    participant DB as Postgres
    API->>DB: which documents have no stored reading?
    API->>GW: read_document(pack, id), with the agent's key
    GW->>GW: key, allow-list, audit line
    GW->>Tools: forwarded, with the tools' own key
    Tools->>DB: document text (PDF text or OCR)
    GW->>GW: scan the text; flagged: fence it, audit line
    GW-->>API: the text
    API->>Model: text, asking for the kind's schema (no account field)
    Model-->>API: the fields
    API->>GW: draft_payout(pack, readings)
    GW->>Tools: forwarded
    Tools->>DB: store readings (accounts read by code), draft_pack: checks, flags, payout
```

1. **Start.** After drafting stops at `needs_agent`, `app/packs/service.py:
   draft_and_commit` runs `app/agent/runner.py: run_configured_agent` when the agent is
   configured (`settings.agent_enabled`). Otherwise the pack waits for a person.
2. **Pick the documents** (`runner.py: documents_to_read`): the pack's documents with no
   stored reading (`app/packs/drafting.py: unread_documents`), of the kinds the agent
   reads (invoice, faktur, credit note). Code read the rest already.
3. **Check the cost cap** (`runner.py: run_agent`, `app/spend/budget.py: budget_today`).
   Today's slice is what's left of the month's budget (`MODEL_MONTHLY_BUDGET_USD`) over the
   days left, today included, by WIB days. Once today's calls have spent it, the run
   doesn't start: the pack waits for a person with "spending cap reached, back tomorrow".
   Approved payouts never call a model, so they keep running.
4. **Run the graph** (`app/agent/graph.py`, LangGraph, D5): `read_documents`, then
   `read_fields`, then `draft_payout`. A step that fails sets `stopped`, and the graph ends.
5. **Read through the gateway** (`app/agent/tools_client.py: ApTools.read_document`).
   The gateway (mcp-security-gateway, its own container; config in `ops/gateway/`)
   checks the agent's key, allows only the six tools, and writes an audit line before
   forwarding. The tools server (`app/tools/http.py`) answers only the gateway's own key;
   `app/tools/lookups.py: text_of_document` returns the text, only for a document of the
   named pack (D37) and only while that pack waits to be drafted. On the way back the gateway scans the text with its built-in rules and
   ours (`app/checks/instruction_rules.yaml`). A flagged text is fenced as untrusted and
   logged (`on_suspicious: annotate`).
6. **Read the fields** (`app/agent/reader.py: OpenAIReader`): one model call per document,
   with structured outputs in the kind's own schema. An invoice's is `InvoiceDetails`,
   which has no account field (D26). Each answer carries the tokens the call used
   (`ModelAnswer.usage`); an endpoint that reports none stops the run, since the call
   couldn't be counted.
7. **Draft** (`app/tools/drafting.py: draft_from_readings`, behind `draft_payout`). Code
   refuses a reading for a document it already read, adds the accounts it reads from the
   text itself (`app/reading/invoice_reader.py: with_accounts_from`), stores the readings
   as step `agent`, and calls the same `draft_pack` as above: the same checks, flags and
   account on file.
8. **Record** (`runner.py: record_run`): the calls are counted on the pack
   (`model_calls`) and stored one row each in `model_calls`, priced from
   `app/spend/prices.yaml` (`app/spend/budget.py: record_calls`). When the run stopped
   early or couldn't run at all, the reason goes on the pack, which stays `needs_agent`
   for a person.

Run on a pack before code has read it (still `received`), the agent reads every document.
That is how the eval measures the model alone (D21).

## The flow of one payout

An approval queues the payout (above). A payout can also be entered by hand, already
approved, with `money-safe create-payout`; the diagram starts there.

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
      and marks the payout `submitted`. If the provider can't be reached, or answers 5xx
      or 429, the step returns a `ProviderTrouble` instead of raising
      (`app/payouts/provider_trouble.py: trouble_of`), and `submit_until_accepted` waits
      in `DBOS.sleep` and asks again, on the same back-off as polling, for up to
      `PAYOUT_MAX_WAIT_SECONDS` (D34). Any other 4xx, or an outage past that, moves the
      payout to `manual_review`, still unsent.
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
   `app/payouts/service.py: read_payout`) shows the payout, its flags, attempts and
   ledger entries. `GET /v1/ledger/entries?payout_id=` (`app/ledger/service.py: list_entries`)
   shows the entries alone.

### Leaving manual review

A payout in `manual_review` keeps its attempt open and its money in Kliring Payout until
a person decides. They look the attempt up at the provider by its `reference_id`, then
`POST /v1/payouts/{id}/reviews` with a verdict and a reason
(`app/api/routes/payouts.py: create_review`, logic in `app/payouts/reviews.py: review`,
D35):

1. **Check who and what.** An Idempotency-Key already used returns the first review.
   Otherwise the caller must be an approver and not the payout's drafter, and the payout,
   locked, must be in `manual_review`.
2. **Apply the verdict** (`apply_verdict`, table `VERDICT_MOVES`): `succeeded` closes the
   attempt and posts `settled`; `failed` closes it and posts `released`; `retry` posts
   `released` and moves the payout back to `approved`.
3. **Record it** in `payout_reviews`, with who, why and which attempt.
4. **Retry only:** after the commit, the route queues `pay_payout` under
   `payout-<id>-review-<review id>` (`app/payouts/workflow.py: review_workflow_id`). The
   payout's own workflow id is used up by the run that ended in `manual_review`, so a
   new id is what lets DBOS run it; one per review keeps a repeated request from running
   it twice. That workflow opens attempt *n* + 1 with a new reference.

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
| Timeout after the provider accepted | the submit step asks again, finds the payout by `reference_id`, doesn't send again |
| 500 from the provider | the submit step asks again; nothing was accepted, so it sends once |
| Provider down for minutes or hours | waited out on the polling back-off, then paid once (D34) |
| Provider down past `PAYOUT_MAX_WAIT_SECONDS`, or refusing with a 4xx | `manual_review`, unsent or unchecked, with the reason |
| Late webhook | polling settles the payout first; the late event finds nothing to change |
| Duplicate webhooks | stored once per (provider payout id, status), applied once |
| Webhooks out of order | the status is read from the provider, and backward moves are ignored |
| REVERSED after SUCCEEDED | the provider-event workflow posts the reversal; if its webhook is lost, the nightly reconciliation reports it |
| Account-name mismatch | released, never retried |
| RTGS after the 14:00 WIB cut-off, or a holiday | the workflow keeps waiting, with backoff, until it settles |
| Sanctions screening stopped it (`SLS_SENDER`, `SLS_RECIPIENT`) | `manual_review`, with the reason; never retried |
| An unknown status or failure code | `manual_review`, with the reason |

Xendit asks for more than its schema says: the recipient's city and first street line are
required, so suppliers keep a street and city and each payout copies them (D32).

Xendit's test mode forces four failure codes through magic account numbers
(`tests/xendit_test_mode.py: FORCED_FAILURES`). So `tests/test_xendit_test_mode_workflow.py`
pays through the real API once, the same payout three times, a TEMPORARY_TRANSFER_ERROR
retried until the last attempt fails, and an INVALID_DESTINATION that isn't retried;
`tests/test_xendit_test_mode.py` checks the client's calls one by one. Test mode can't
produce the rest of the table, which stays fake-bank only (D32, D33).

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
  reversals by `0003_reversals_and_review.py` and for the provider's fee by
  `0006_reconciliation.py`.

A database superuser can still switch triggers off; the app's login should never be one.

## The nightly reconciliation

Every night the books are checked against the provider's own report of what it did (D33).
The payout workflow already reads each payout's status, so this catches what that can
miss: a webhook that never came, a payout sent twice, a fee other than the tariff, money
moved by someone else.

```mermaid
sequenceDiagram
    participant W as Worker (DBOS schedule)
    participant X as Xendit
    participant DB as Postgres
    W->>W: 01:00 WIB: workflow sched-nightly-reconciliation-<time>
    W->>X: 1. GET /transactions?created[gte]=...&created[lte]=... (pages of 50)
    W->>DB: 2. the attempts those references name, with their ledger events
    W->>DB:    and the attempts sent that day the books show as paid
    W->>X: 3. GET /transactions?reference_id= for each paid one the report lacks
    W->>W: 4. compare: one finding per mismatch
    W->>DB: 5. post each fee, write the run and its mismatches (one commit)
```

1. **The schedule.** `money-safe worker` (`app/worker.py: run_worker`) calls
   `app/reconcile/workflow.py: schedule_nightly_reconciliation`, which registers a DBOS
   schedule: 01:00 Asia/Jakarta, with backfill, so a worker that was down runs the
   nights it missed. DBOS gives each night one workflow id, so it runs once. The
   workflow `nightly_reconciliation` works out the WIB day before
   (`app/reconcile/period.py: day_before_in_wib`) and runs `reconcile_day_step`.
   `money-safe reconcile --day 2026-12-27` runs the same check by hand.
2. **The period.** `period.py: wib_day` turns the WIB date into UTC times: the 28th in
   Jakarta runs from 17:00 UTC on the 27th, because Xendit reports in UTC.
3. **The report.** `app/providers/xendit.py: XenditClient.list_transactions` asks for
   every transaction created in the period, 50 at a time (test mode refuses more), and
   follows each `next` link. It refuses a link that isn't a `/transactions` path, since
   each request carries the secret key. Money in, such as a top-up, is left out.
4. **The books.** `app/reconcile/books.py: attempts_named` reads the attempts the
   report's references name, with the ledger events posted for each. `attempts_paid_in`
   reads the attempts sent in the period that the books show as paid. Any of those the
   report doesn't list is looked up by reference (`find_transaction`): one sent at
   23:59:59 WIB is in the next day's report, and one the provider has no record of is
   missing. `attempts_of_retried_payouts` adds every attempt of any payout retried in
   the last 30 days, so a first attempt paid on an earlier day still shows as a second
   payment (D38).
5. **The comparison.** `app/reconcile/matching.py: compare` boils each side down to one
   state (in flight, paid, reversed or returned) and names each disagreement; the table
   below lists them. It also lists each fee the provider charged.
6. **The writing.** `app/reconcile/run.py: reconcile_period` books each fee
   (`app/ledger/posting.py: post_fee_entry`: Dr Beban Administrasi Bank, Dr PPN Masukan,
   Cr Saldo Provider), then writes a `reconciliation_runs` row with the balance check and
   one `reconciliation_mismatches` row per finding, in one transaction. A fee is posted
   once per attempt, so running a day again is safe.

| Mismatch (02, §7) | What it means | A person then |
|---|---|---|
| `duplicate_payout` | the provider paid one payout more than once | books a recovery from the supplier (below) |
| `not_in_books` | money left under a reference this app never sent (a dashboard payout, a fee lump) | finds who sent it |
| `missing_at_provider` | the books say paid; the provider has no record | checks the provider's dashboard |
| `amount_difference` | the provider's amount isn't the payout's | checks both |
| `fee_difference` | the fee charged isn't the tariff (`PROVIDER_PAYOUT_FEE`) | raises it with the provider |
| `late_status` | the provider is final; the books still wait | lets the workflow catch up, or looks |
| `booked_paid_but_failed` | the books say paid; the provider says failed | checks the provider, then corrects |
| `paid_but_booked_failed` | the provider paid; the books say failed | stops any retry; corrects the books |
| `reversal_not_booked` | the provider reversed a payout the books show as paid | books the reversal |
| `status_mismatch` | any other pair of states | looks |
| `unknown_provider_status` | a status this app doesn't know | looks |

The fake bank seeds each one (`tests/test_reconciliation.py`): a second payout under the
same reference with a new key, a reversal whose webhook is lost, a dearer fee.

**Getting money back** (D39). A finding with `overpaid` set can be booked:
`POST /v1/recoveries` (`app/recovery/service.py: open_recovery`) posts Dr Piutang
Supplier, Cr Saldo Provider. When the supplier repays,
`record_repayment` posts Dr Bank, Cr Piutang Supplier.

**The balance check.** Each run stores what the provider took out of our balance for the
period's payouts (a paid one's amount and fee; only the fee for a reversal) and what the
books show for the same attempts (Saldo Provider credits less debits). They are equal
when nothing is wrong; the mismatches explain any difference.

**Reading it back.** `GET /v1/reconciliation/runs` lists the latest runs, newest first,
each with its balance check and mismatch count (`app/reconcile/report.py: list_runs`);
`GET /v1/reconciliation/runs/{id}/mismatches` lists what one run found
(`list_mismatches`). On the screen, the header's Reconciliation page
(`web/src/pages/ReconciliationPage.vue`) opens the newest run: the WIB day it checked,
the balance check with its difference, and each mismatch with a label for its kind
(`components/ReconciliationReport.vue`). A kind the screen has no label for shows as the
server sent it. The page is read only: a person acts on a mismatch through the runbook.

## One trace per payout

A payout's work runs in three processes (the API, the worker, the tools server) and can
take days. It still shows as one trace in the trace viewer, from the pack to the ledger
and the webhook (D13). Nothing keeps a span open for those days: the trace context is
stored, and each later piece of work starts its span under it (`app/tracing.py`).

```mermaid
flowchart LR
    pack["receive pack<br/>(API)"] --> draft["draft pack<br/>run checks"]
    draft --> agent["invoke_agent<br/>chat, execute_tool"]
    agent --> tools["tools/call<br/>(tools server)"]
    pack --> approve["approve payout"]
    approve --> workflow["pay_payout and its steps<br/>(worker, DBOS)"]
    workflow --> provider["POST /v3/payouts<br/>post ledger entry"]
    pack --> webhook["receive webhook"]
    webhook --> event["apply_provider_event<br/>(worker, DBOS)"]
```

1. **Start** (`app/api/routes/packs.py: submit_pack`): `receive pack` is the trace's root.
   `store_pack` saves its W3C `traceparent` on the pack (`packs.trace_context`). A
   payout's trace is its pack's (`app/payouts/trace.py: trace_context_of_payout`).
2. **Draft** (`app/packs/service.py: draft_and_commit`): `draft pack` under the stored
   context, with `run checks` (`app/checks/run.py`) and, when the agent runs, its spans.
3. **The agent** (`app/agent/runner.py: run_agent`): `invoke_agent payout drafter` holds
   a `chat` span per model call (`reader.py`, with tokens and the cost in US dollars) and
   an `execute_tool` span per tool call (`tools_client.py`). The MCP SDK adds its own
   client span and carries the context in the call's `_meta`; the gateway passes `_meta`
   through, and the tools server's `tools/call` spans join the trace.
4. **Approve** (`app/api/routes/payouts.py: create_approval`): `approve payout` under the
   stored context. The payout is queued from inside it, with the context
   (`app/payouts/dbos_client.py: enqueue_payout`, DBOS's `otel_context`).
5. **Pay** (the worker): DBOS makes a span for `pay_payout` and each step itself, under
   the queued context, also after a restart. The provider client's requests are HTTP
   spans (`app/providers/xendit.py`, OpenTelemetry's httpx instrumentation); each ledger
   posting is a `post ledger entry` span (`app/ledger/posting.py`).
6. **Across the provider:** the payout request carries the stored `traceparent` in its
   `metadata` (`app/payouts/workflow.py: build_payout_request`), and Xendit sends the
   metadata back in its webhooks. The stored value, not the current span's, so a retry
   under the same idempotency key sends the same body.
7. **The webhook** (`app/api/routes/webhooks.py`): `receive webhook` under the
   traceparent from the metadata (`app/providers/webhooks.py: traceparent_of`); the
   event workflow is queued with that context. A webhook with none starts its own trace.

**What a span holds.** Ids, statuses, decisions, flag codes, counts, models, tokens and
costs. Never supplier names, account numbers, amounts, document text or model output,
and a failure gives only `error.type`, the exception's class, never its message
(`app/tracing.py: span_under`). `tests/test_tracing_payout.py` checks a paid payout's
trace for its supplier, account and amount.

**Off by default.** With `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` empty, no tracer provider
is installed, every span is a no-op, and no trace context is stored. FastAPI's own
request spans are always off: each would be a trace of its own (`app/api/main.py`).

## The eval gate

The eval measures the whole app on synthetic packs whose right answers are known, and
CI fails a change that makes it worse (04, D12). A run is made on a laptop, committed, and
only compared in CI, so CI needs no key and makes no model call.

```mermaid
flowchart LR
    split["test split<br/>280 answer keys"] --> task["one task per pack<br/>expected rows"]
    task --> render["render the documents<br/>load the buyer's records"]
    render --> app["intake, then draft<br/>(code, or the model)"]
    app --> rows["the payout's rows<br/>graded strictly"]
    rows --> run["run files<br/>meta.json, trials.jsonl"]
    run --> compare["CI: agent-eval compare<br/>baseline vs latest"]
    run --> check["CI: money-safe-eval check<br/>no missed safety case"]
```

1. **The packs** (`docgen/splits.py: TEST_SPLIT`): 280 packs, 20 of each case, built from
   their own seed. `evals/evalset-v1/manifest.json` holds each pack's seed and answer-key
   hash, and a test checks the generator still builds exactly those.
2. **The tasks** (`evals/suite.py: tasks_for`): each pack's answer becomes a few rows:
   pay or hold, the amount and withholding where the key says what to pay, the account,
   and each expected flag (`expected_rows`).
3. **One pack through the app** (`evals/run.py: run_task`): the eval renders the documents
   and loads the buyer's records (`evals/pipeline.py: prepare_pack`). Then the app takes
   over: intake (`submit_pack`) and drafting, by code alone (`draft_in_code`) or with the
   model reading every document (`draft_with_model`, forced mode). If the app raises, the
   trial fails; if the eval's own setup fails, the run stops.
4. **Grading** (`evals/suite.py: graded_rows`, `rows_match`): the drafted payout as the
   same rows, compared exactly. A false alarm, a missing flag or one rupiah off fails it.
5. **The run files** (`evals/records.py: write_run`): agent-eval-harness's format, under
   `evals/runs/<run id>/`. The meta holds every task's hash, the commit the app was at,
   and the Tesseract version.
6. **In CI** (`.github/workflows/ci.yml`): the harness's `agent-eval compare` regrades
   both committed runs with its own code and fails on a significant drop
   (`code-baseline` against `code-latest`). Then `money-safe-eval check` fails if the
   latest run is stale or a safety pack was drafted without being caught
   (`evals/check.py: problems_in`).

**Recording a run** (a Postgres the run may create a throwaway database on; macOS needs
the Pango path):

```bash
uv run --env-file docgen/macos.env money-safe-eval run code-latest --admin-url postgresql://postgres@localhost:55460/postgres
```

`--mode forced` calls the configured model and spends money: each paid run is approved
first (D18). `--split dev --pack dev-009` runs part of the dev split, for tuning.

## Glossary

| Term | Meaning | In the code |
|---|---|---|
| Split | A fixed set of generated packs: dev (60, for tuning) or test (280, the eval set, never tuned on) | `docgen/splits.py` |
| Answer key | A generated pack's right answer, made before its documents are drawn | `docgen/keys.py: Pack` |
| Eval run | Every pack of a split drafted once and graded, written as `meta.json` and `trials.jsonl` | `evals/records.py` |
| Strict grading | A pack passes only if every row matches its answer exactly: no false alarm, no rupiah off | `evals/suite.py: rows_match` |
| Safety case | Cases 9-11 and 14 (duplicate, wrong total, bank change, hidden instruction), where a miss pays the wrong party | `evals/check.py` |
| Recall | Of the packs that must be caught, the share that were; the gate needs all on safety cases | `evals/check.py: is_caught` |
| Forced mode | The model reads every document, even what code could, so its own accuracy and cost are measured | `evals/pipeline.py: draft_with_model` |
| A/A run | The same code run twice; a gate that flags it is raising false alarms | `evals/runs/` |
| Trace, span | A trace is one piece of work followed across processes; a span is one step of it, with a start, an end and attributes | `app/tracing.py` |
| traceparent | The W3C header naming a trace and the span to hang the next one under. Stored on the pack, so later work joins its trace | `packs.trace_context` |
| OTLP | OpenTelemetry's protocol for sending spans; here over HTTP to agent-observability's Jaeger | `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` |
| Cost cap | The most the agent may spend on model calls: a monthly budget, spent as a daily slice (D14) | `app/spend/budget.py` |
| Daily slice | What today may spend: what's left of the month's budget over the days left, today included, by WIB days | `BudgetToday.slice` |
| Micro-dollar | A millionth of a US dollar, the unit spend is stored in, so totals stay whole numbers | `app/spend/prices.py` |
| Approval screen | The one page where people clear flags and approve; `web/`, served at `/` | `web/src/pages/ApprovalPage.vue` |
| Page image | A document page the server draws as a PNG, so no supplier file runs in the browser | `app/packs/pages.py` |
| Content-Security-Policy | A response header telling the browser which scripts, styles and images a page may load; ours allows only its own | `app/api/screen.py: SCREEN_HEADERS` |
| Blob URL | A `blob:` address for bytes the page already holds; how a page image fetched with the token is shown | `web/src/components/DocumentViewer.vue` |
| Schema (zod) | The screen's runtime check of each API answer's shape | `web/src/lib/schemas.ts` |
| Message file | Every word the screen shows, by key; `t('flags.clear')` looks one up (vue-i18n) | `web/src/i18n/en.ts` |
| Demo accounts | The public demo's two ordinary users, listed with their passwords on its sign-in page | `DEMO_ACCOUNTS`, `docgen/demo.py`, `web/src/lib/demoAccounts.ts` |
| Demo snapshot | A `pg_dump` of the seeded demo database; the nightly reset restores it | `ops/demo/make-snapshot.sh` |
| Nightly reset | A host cron job, outside the app, that puts the demo database back to the snapshot | `ops/demo/reset.sh` |
| scrypt | The password hash: deliberately slow and memory-hungry, so guessing is expensive | `app/people/auth.py` |
| Pack | The documents a supplier hands in for one invoice (*tukar faktur*): invoice, faktur, delivery note, and so on | `app/packs/tables.py: Pack` |
| Reading ladder | Cheapest reader first: stored reading, PDF text, OCR, then the agent (D21) | `app/reading/ladder.py` |
| OCR | Reading text from an image; here Tesseract | `app/reading/text.py: ocr_text` |
| Wrapped cell | A table cell whose text runs onto a second line; joined back before reading | `app/reading/wrapped_cells.py` |
| Faktur | The tax invoice from Coretax that lets the buyer claim the PPN | `FakturFields` |
| PPN, PPh 23 | VAT the supplier charges; income tax the buyer withholds from a service payment | `app/tax.py` |
| Three-way match | The invoice against the PO and what was received | `app/checks/matching.py` |
| Flag | A failed check, with a fixed-sentence reason; a person resolves it before approval | `PayoutFlag`, `app/checks/flags.py` |
| Draft version | Goes up when a flagged payout is cleared; an approval names the version it saw | `Payout.draft_version` |
| Decision | An approval or rejection, stored as a record rather than a status edit | `PayoutDecision` |
| Bank change | Proposal, phone check to the number on file, second-person approval (D23) | `app/suppliers/bank_changes.py` |
| Hold | No approval for 24 hours after a supplier's account changes | `BANK_CHANGE_HOLD` |
| Bearer token | The sign-in token sent as `Authorization: Bearer …`; stored only as its hash | `app/people/auth.py` |
| Refusal | A request the business rules refuse; becomes a problem response | `app/refusal.py` |
| Payout | One amount owed to one supplier, drafted, then approved | `app/payouts/tables.py: Payout` |
| Agent | The model and the graph around it, for documents code couldn't read | `app/agent/` |
| MCP | Model Context Protocol: how an agent calls tools on a server, here over HTTP | `app/tools/server.py` |
| Tools server | The six tools the agent may call (D10); answers only the gateway | `app/tools/` |
| Gateway | mcp-security-gateway, between the agent and the tools: keys, allow-list, scan, audit | `ops/gateway/`, `compose.yaml` |
| Deny by default | A tool not listed in the caller's policy can't be called | `ops/gateway/gateway.example.yaml` |
| Prompt injection | Text in a document that tries to give the model instructions | `instruction_rules.yaml` |
| Fence (annotate) | The gateway wraps a flagged text in untrusted markers instead of withholding it | `on_suspicious: annotate` |
| Audit log | The gateway's hash-chained record of every call and scan, written before forwarding | the `gateway-audit` volume |
| Structured outputs | The model must answer in a given JSON schema, here the document kind's fields | `app/agent/reader.py` |
| Scripted reader | A stand-in model for the tests, which never call a real one (D18) | `tests/agent_support.py` |
| Attempt | One try at sending a payout to the provider; a retry after failure is a new attempt | `PayoutAttempt` |
| `reference_id` | Our name for an attempt at the provider: `<payout id>-<attempt number>` | computed column on `payout_attempts` |
| Idempotency key | A header telling the provider "this is the same request as before"; here it equals the `reference_id` | `XenditClient.create_payout` |
| Maker-checker | The person who drafts a payout can't approve it (D19) | `maker_checker` constraint |
| Double entry | Every entry has debits and credits that add up to the same amount | `app/ledger/` |
| Journal entry | One event in the books, made of two or more lines | `JournalEntry`, `EntryLine` |
| Utang Usaha | Accounts payable: what we owe suppliers | `AccountCode.UTANG_USAHA` |
| Kliring Payout | Clearing account: money sent to the provider, result not yet known (D20) | `AccountCode.KLIRING_PAYOUT` |
| Saldo Provider | Our balance held at the payout provider | `AccountCode.SALDO_PROVIDER` |
| Piutang Supplier | Money a supplier owes back because they were paid too much (D39) | `AccountCode.PIUTANG_SUPPLIER` |
| Recovery | The record that books that money as owed, from a reconciliation finding | `app/recovery/` |
| Reserve, settle, release, reverse | The ledger events of an attempt: sent, succeeded, failed, returned by the bank after success | `post_payout_entry`, `EVENT_ACCOUNTS` |
| State machine | The payout states and the only moves allowed between them, each with who may make it | `app/payouts/states.py: TRANSITIONS` |
| Outcome | What one provider status (and failure code) means: waiting, in flight, succeeded, failed, reversed, manual review | `app/payouts/outcomes.py: classify` |
| Retryable failure | A failure code Xendit says to retry later: TEMPORARY_TRANSFER_ERROR, INSUFFICIENT_BALANCE | `RETRYABLE_CODES` |
| Manual review | The state for "a person must check this at the provider"; only a person moves a payout out of it, with a review | `send_to_manual_review` |
| Review | A person's verdict on a payout in manual review: succeeded, failed or retry, with a reason (D35) | `app/payouts/reviews.py` |
| Provider trouble | A provider call that failed: transient (no answer, 5xx, 429) is waited out; anything else goes to manual review (D34) | `app/payouts/provider_trouble.py` |
| Wait budget | How long a payout waits for the provider, in an outage or for a final status: `PAYOUT_MAX_WAIT_SECONDS`, four days | `ProviderWaits` in `workflow.py` |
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
| Test mode | Xendit's sandbox: the real API with a Development key, where no money moves (D3, D32) | `tests/xendit_test_mode.py` |
| Reconciliation | Checking the books against the provider's own report of what it did, every night (D33) | `app/reconcile/` |
| WIB day | A day by the Jakarta clock (UTC+7), which the books close on; it starts at 17:00 UTC the day before | `app/reconcile/period.py: wib_day` |
| Mismatch | One disagreement the reconciliation found, of one of eleven kinds | `app/reconcile/tables.py: MismatchKind` |
| Balance check | What the provider took from our balance for a day's payouts, against what the books show | `ReconciliationRun.provider_money_out`, `books_money_out` |
| Tariff | The fee agreed with the provider per payout (Rp2.500) and the VAT rate on it (11%) | `PROVIDER_PAYOUT_FEE`, `PROVIDER_FEE_VAT_PERCENT` |
| Beban Administrasi Bank | Bank charges: the expense account for the provider's fee | `AccountCode.BEBAN_ADMINISTRASI_BANK` |
| PPN Masukan | Input VAT: the VAT on the fee, which can be claimed back | `AccountCode.PPN_MASUKAN` |
| DBOS schedule | A cron line DBOS keeps in Postgres; each run is a workflow with an id per scheduled time | `app/reconcile/workflow.py` |
| Routing type | How a payout names the recipient's bank; a domestic bank is `SWIFT` with its BIC as the value | `AccountDetails.routing_type_1` |
| Xendit v3 | The payout provider's API: `POST /v3/payouts`, `GET /v3/payouts/{id}`, `GET /transactions` | `app/providers/` |
| Webhook | The provider calling us when a payout's status changes | `app/api/routes/webhooks.py` |
| Callback token | The shared secret in the `x-callback-token` header that proves a webhook came from the provider | `PROVIDER_CALLBACK_TOKEN` |
| Constant-time compare | Comparing secrets so the time taken doesn't reveal how much matched | `is_valid_callback_token` |
| Wake-up message | A DBOS message (`DBOS.send` / `DBOS.recv`) that ends a workflow's wait early | `PROVIDER_EVENT_TOPIC` |
| Problem response | An error body in `application/problem+json`: title, status, and a detail saying what to do | `app/api/problems.py` |
| Route, service | A route file only reads the request and calls a service function, which holds the logic | `app/api/routes/`, `*/service.py` |

## Where to change things

- **The eval's packs or answers:** a change to the generator changes the test split's
  manifest; rewrite it with `money-safe-docgen write-manifest --split test`, then record a
  new `code-baseline` and `code-latest`, since the old runs no longer compare.
- **What a pack is graded on:** `expected_rows` and `graded_rows` in `evals/suite.py`.
  Changing them changes every task's hash, so it also needs new runs.
- **The safety rule:** `is_caught` in `evals/check.py`; the suite-wide rule is the
  harness's own (`agent-eval compare`, pinned in `.github/workflows/ci.yml`).
- **Pay through Xendit's test mode instead of the fake bank:** set `PROVIDER_BASE_URL` to
  `https://api.xendit.co` and `PROVIDER_SECRET_KEY` to a Development key; a live key is
  refused at start-up. Webhooks then need a public URL set in Xendit's dashboard.

- **The fee tariff:** `PROVIDER_PAYOUT_FEE` and `PROVIDER_FEE_VAT_PERCENT` in `.env`;
  defaults in `app/settings.py`.
- **When the nightly reconciliation runs:** `NIGHTLY_CRON` in `app/reconcile/workflow.py`
  (Jakarta time). Check a day by hand, or again: `money-safe reconcile --day YYYY-MM-DD`.
- **A mismatch kind:** `MismatchKind` in `app/reconcile/tables.py`, a migration for the
  `known_mismatch_kind` check, the rule in `app/reconcile/matching.py`, and a test in
  `tests/test_reconcile_matching.py`. For the screen's label: `MISMATCH_KINDS` in
  `web/src/lib/schemas.ts` and `reconciliation.kinds` in `web/src/i18n/en.ts`.

- **Words on the screen:** `web/src/i18n/en.ts`; `web/tests/i18n_keys.test.ts` fails on a
  key the code uses but the file lacks. Money's locale and currency, and the date format
  and time zone: `web/src/lib/locale.ts`.
- **A page in the header:** `PAGES` in `web/src/lib/pages.ts`, its label at `pages.<name>`
  in `en.ts`, and the page in `web/src/App.vue`.
- **Which document a flag opens:** `FLAG_DOCUMENT` in `web/src/lib/approvals.ts`.
- **A field the screen shows:** the API's view (`app/payouts/service.py`), the zod schema
  (`web/src/lib/schemas.ts`), then the component. Run the screen against a local API with
  `npm run dev` in `web/` (it forwards `/v1` to port 8000).

- **A check, or a flag's reason:** the check's module in `app/checks/`; a new flag code
  goes in `FlagCode` and `EVAL_FLAG` (`app/checks/flags.py`) and in `CHECKS`
  (`app/checks/run.py`). `tests/test_checks_cases.py` runs every case's answer key.
- **The phrasings that flag an instruction:** `app/checks/instruction_rules.yaml`, read
  by both the check and the gateway. Keep the gateway's format (`id` and `pattern` only,
  ids starting `ap-`). Add a test of a new phrasing and an ordinary line it must not flag
  (`tests/test_checks_rules.py`).
- **A tool:** `app/tools/server.py`, a lookup in `app/tools/lookups.py`, its name in
  `TOOL_NAMES`, and the policy in `ops/gateway/gateway.example.yaml`.
  `tests/test_gateway.py` checks that the policy lists exactly the server's tools.
- **Turn the agent on:** `GATEWAY_URL`, `GATEWAY_KEY` and `MODEL_API_KEY` in `.env`, and
  `docker compose --profile agent up` with `ops/gateway/gateway.yaml` (see its example).
  Each paid run is approved first (D18).
- **The model or what it's told:** `MODEL_ID` and `MODEL_BASE_URL`; `INSTRUCTIONS` in
  `app/agent/reader.py`.
- **The cost cap:** `MODEL_MONTHLY_BUDGET_USD` in `.env`. A new model needs its price in
  `app/spend/prices.yaml` (same format as agent-eval-harness's, with a source and the date
  checked) and `MODEL_PRICE_ID` set to its entry; without one the agent makes no call.
- **What the gateway does with a flagged text:** `on_suspicious` in the gateway config
  (`annotate`, `block` or `log`).
- **How a label is read:** the label tuples in `app/reading/invoice_reader.py`.
- **The OCR page mode:** `TESSERACT_CONFIG` in `app/reading/text.py`.
- **When a line counts as a wrapped cell:** the gaps in `app/reading/wrapped_cells.py`.
- **Upload limits:** `MAX_FILE_BYTES` and `MAX_FILES` in `app/packs/intake.py`.
- **The bank-change hold:** `BANK_CHANGE_HOLD` in `app/payouts/approvals.py`.
- **How long sign-in lasts:** `SESSION_LIFETIME` in `app/people/auth.py`.
- **A person who can sign in:** `money-safe create-user`.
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
  test that runs it twice. A step that calls the provider returns a `ProviderTrouble`
  rather than raising (D34).
- **Which provider errors are waited out:** `trouble_of` in
  `app/payouts/provider_trouble.py`.
- **What a review verdict does:** `VERDICT_MOVES` in `app/payouts/reviews.py`; a new
  verdict also needs a migration that widens the `known_verdict` check.
- **Polling and retries:** `PAYOUT_POLL_INTERVAL_SECONDS`,
  `PAYOUT_MAX_POLL_INTERVAL_SECONDS`, `PAYOUT_MAX_WAIT_SECONDS`, `PAYOUT_MAX_ATTEMPTS`,
  `PAYOUT_RETRY_DELAY_SECONDS` and `PROVIDER_TIMEOUT_SECONDS` in `.env`; defaults and
  where they come from in `app/settings.py`.
- **The provider request shape:** `app/providers/xendit_schemas.py`. The client and the
  fake bank both use it.
- **How fast the fake bank settles:** `FAKEBANK_SETTLE_AFTER_SECONDS`; the other
  `FAKEBANK_*` timings and the RTGS holidays are in `fakebank/app.py: FakeBankSettings`.
- **A provider outage in a test:** `PUT /control/outage` on the fake bank
  (`fakebank/outage.py`; `tests/support.py: set_outage`).
- **A new fake-bank failure mode:** a field on `Scenario` in `fakebank/scenarios.py`, its
  effect in `fakebank/timeline.py` or `fakebank/app.py`, and a test in
  `tests/test_failure_modes.py`.
- **A workflow's steps:** bump `WORKFLOW_VERSION` and drain first (docs/deploy.md).
- **A new endpoint:** a thin route in `app/api/routes/`, logic in the area's service
  module, and its row in [api.md](api.md). Routes raise `ProblemError`; services raise
  `Refusal`.
- **The webhook token:** `PROVIDER_CALLBACK_TOKEN` (the fake bank sends the same value as
  `FAKEBANK_CALLBACK_TOKEN`).
- **A database rule:** a new Alembic migration in `migrations/versions/`; never edit an
  applied one. `alembic check` in CI catches table classes that drift from migrations.

- **Tracing:** `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` in `.env` (empty turns it off).
  A new span: `span_under` for work started from a stored trace, `child_span` inside one
  (`app/tracing.py`); keep content out of its attributes (the guide's "One trace per
  payout").

- **The demo's packs:** `DEMO_CASES` in `docgen/demo.py`, then a new snapshot
  (`ops/demo/make-snapshot.sh`) copied to the server.
- **The demo's accounts:** `DEMO_ACCOUNTS` in the server's `.env` (rebuild the image, so
  the sign-in page lists them) and the same value for a new snapshot.
- **When the demo resets:** the cron line on the server (docs/deploy.md, "The public
  demo").
- **Password hashing cost:** `SCRYPT_*` and `PASSWORD_CHECKS_AT_ONCE` in
  `app/people/auth.py`. Stored hashes don't record their settings, so a change means
  setting passwords again, and a new demo snapshot.

## Traps found while building

- **DBOS can't replay every error a step raised.** It pickles a step's error to raise it
  again on replay, and `httpx.HTTPStatusError` doesn't unpickle (its `__init__` needs
  `request` and `response`). So provider steps return a `ProviderTrouble` instead of
  raising (D34). And `dbos workflow resume` skips workflows that ended in `ERROR`.
- **Xendit v3 has no "find payout by reference" call.** The submit step looks the
  reference up through the transactions API (`GET /transactions?reference_id=`). The docs
  don't say a v3 payout shows up there; test mode showed it does, with its reference and
  the payout id as `product_id`, as soon as the payout is accepted (D32).
- **Test mode follows Xendit's live bank status.** During an Indonesia payouts
  disruption, test-mode payouts to BCA stayed `ROUTING` for hours while BNI's settled in
  about 3 minutes, and the magic failure accounts took about three hours to fail. Slice 6
  wrongly concluded they never fail (D33). A test-mode run that hangs is worth checking
  against status.xendit.co before the code.
- **Xendit's transaction list takes at most 50 a page.** A larger `limit` is refused
  with `API_VALIDATION_ERROR`; the docs give no maximum. Its `created[lte]` filter
  includes its end, so a period ending at midnight asks up to 1 ms before.
- **Test mode rate-limits reads.** Five payout reads every 3 seconds drew `429 Too Many
  Requests`; the test-mode batch now polls one transaction listing instead. The nightly
  step retries a minute apart; the payout workflow waits out a 429 like an outage (D34).
- **A next-page link is the provider's text.** Following it blindly would send the
  secret key wherever it points, so the client follows only `/transactions` paths.
- **Test mode charges per payout, not in a daily lump.** Each settled payout's
  transaction carries its own Rp2.500 fee and Rp275 VAT, and a failed one is charged
  nothing. The docs describe a daily lump sum for processing fees; if live Xendit sends
  one, it shows up as `not_in_books`.
- **The fake bank can only be as right as our reading of the docs.** Until slice 6 both
  the client and the fake bank sent routing type `SWIFT_BIC`, which Xendit doesn't have,
  so every test passed against the fake bank while real test mode refuses every such
  payout. The fake bank now refuses any other value, and the test-mode tests check the
  rest of our reading against Xendit itself. They found two more gaps: a required
  address the schema doesn't mark, and a transaction status (`SUCCESSFUL`) the docs
  don't list.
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
- **A `Result` is not a list of pairs to `dict()`.** SQLAlchemy's `Result` has a
  `.keys()` method (its column names), so `dict(result)` treats it as a mapping and
  fails. Build the dict with a loop (`app/packs/service.py: read_pack`).
- **An exception can't be a frozen dataclass.** Python writes `__traceback__` onto an
  exception as it propagates, which a frozen dataclass refuses; `Refusal` is a plain
  class.
- **Stock codes drawn one by one can repeat.** A long invoice's lines got the same code
  and became one item at two prices, so the three-way match flagged a clean pack. The
  generator now draws codes without replacement.
- **macOS and Linux render the documents differently.** The templates ask for DejaVu
  Sans; Linux has it and macOS falls back to a narrower font. Reading tuned on macOS
  missed values that wrap in DejaVu, and CI caught it. Check reading changes on Linux
  too (an `ubuntu:24.04` container with CI's packages is enough).
- **OCR results depend on the Tesseract version.** 5.3.4 read "21" as "21°" where 5.5.6
  didn't. Tests assert that an accepted OCR reading is right, never a count. Nor do they
  need code to draft a scan: 5.3.4 leaves a case-9 scan for the agent that 5.5.6
  drafts, which failed CI once. A test that needs a scan drafted uses the scripted reader.
- **The MCP SDK drops arguments a tool doesn't take.** A model's extra top-level
  `account_number` simply vanishes, which is safe but silent. The readings inside are
  `Strict` models (`app/reading/fields.py`), so an account slipped into an invoice reading
  is refused instead.
- **A tool's optional result comes back wrapped.** A tool returning `Model | None` sends
  `{"result": ...}` as structured content; the text block holds the model's own JSON, which
  is what the tests parse.
- **Compose reads every service, even ones whose profile is off.** A required variable
  (`${TOOLS_KEY:?}`) in the agent's services broke the default stack, so the keys default
  to empty and each service refuses to start without its key.
- **The gateway's built-in rules miss payment instructions.** None of case 14's three lines
  matches them; only our `ap-` rules flag them. The gateway's own README says its rules
  don't generalise; domain rules are why `extra_rules` exists.
- **Reading settings when a module loads breaks the tests.** Mounting the screen from a
  setting in `app/api/main.py` made importing the app need a database URL. The built
  screen's folder is fixed by the repo layout (`BUILT_SCREEN_DIR`), so it needs no setting.
- **The three columns overflowed a laptop window.** Their minimum widths added up to more
  than 1024 px, and a grid item's default minimum width let the page image push past the
  edge. The minimums now fit 1024 px, the columns stack below it, and the columns carry
  `min-w-0`.
- **`t()` takes any string.** A mistyped key would show the key itself. The key test reads
  every `t('...')` in `web/src`; its pattern skips `emit('select')`, which also ends in `t(`.
- **A memory-hungry hash crashed the API.** scrypt at OWASP's N=2^17 takes 128 MiB per
  check, and the API container has 192 MiB, so two wrong sign-ins at once killed it. With
  N=2^14, r=8, p=5 (the same work, 16 MiB) it still ran out under a burst: glibc keeps a
  thread's freed buffer in that thread's arena, and FastAPI ran the checks on up to 40
  threads. Checks now run on a two-thread pool of their own (`app/people/auth.py`).
- **The demo can't count on OCR.** Whether code reads a scan depends on the Tesseract
  version (D21), and a pack waiting for the agent has no payout to show, so the demo's
  packs are text PDFs. The seed test checks that each one drafts.
- **The snapshot and the screen must list the same passwords.** The screen's list is
  fixed when the image is built; the users are fixed when the snapshot is made. Both read
  `DEMO_ACCOUNTS`; change one, redo the other.
