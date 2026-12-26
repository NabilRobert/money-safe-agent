# API

This describes the whole system, so later slices follow it. Each endpoint is marked with
the slice that delivers it; **slices 1 and 2 are built**, the rest is the plan
([03](planning/03-architecture-and-slices.md)). FastAPI serves the live OpenAPI docs at
`/docs`.

## The rule behind the layout

**No endpoint moves money.** An approval only changes a payout's state. The DBOS workflow
does the paying, and the agent never calls this API.

## Four surfaces, each with its own caller and auth

| Surface | Caller | Auth | Reachable from |
|---|---|---|---|
| Public API `/v1/...` | the approval screen (people) | sign-in session; roles `ap_staff` and `approver` (slice 4) | internet |
| Agent tools (MCP server) | the agent, through mcp-gateway | gateway token | internal network only |
| Webhook `/webhooks/xendit/payouts` | Xendit or the fake bank | static `x-callback-token`, constant-time compare | internet |
| Fake bank `/v3/...` | the payout workflow | test key | internal network only |

In slice 1 the two read routes have no sign-in yet: they show synthetic data only, and
sign-in arrives with the approval API in slice 4.

## Public API: state changes are records, never status edits

Level 2 REST, on purpose. A state change is a record (a noun) that is created, so the API
and the audit trail are the same thing. There is **never** a
`PATCH /payouts/{id} {"status": ...}`: it would hide the business rules, and it would let
a client set `succeeded` directly.

### Packs

| Endpoint | What it does | Slice |
|---|---|---|
| `POST /v1/packs` | Upload a document pack; 202 with the pack id, reading starts in the background | 4 |
| `GET /v1/packs/{id}` | Status, documents, the ladder step that read each one, model calls, cost | 4 |
| `GET /v1/packs/{id}/documents/{doc_id}/file` | The document file | 4 |

### Payouts

| Endpoint | What it does | Slice |
|---|---|---|
| `GET /v1/payouts?status=flagged` | The queue | 4 |
| `GET /v1/payouts/{id}` | The payout, its attempts and ledger entries. Later: the draft, checks passed and failed with reasons, the trace id | **1** |
| `POST /v1/payouts/{id}/flags/{flag_id}/resolutions` | Who cleared a flag, and their note | 4 |
| `POST /v1/payouts/{id}/approvals` | Records who approved, when, and which draft version. 403 if the caller drafted it; 409 if it is flagged or its state changed. Takes `Idempotency-Key` | 4 |
| `GET /v1/payouts/{id}/approvals` | The approval history | 4 |
| `POST /v1/payouts/{id}/rejections` | Needs a reason | 4 |
| `POST /v1/payouts/{id}/attempts` | A new attempt after a failure that needs a person; approver only (D22). Slice 2 retries TEMPORARY_TRANSFER_ERROR and INSUFFICIENT_BALANCE on its own; the route with sign-in comes in 4 | 4 |
| `POST /v1/payouts/{id}/reviews` | A person's verdict from `manual_review`: succeeded, failed or retry, with the reason. Slice 2 builds the state and its moves (`app/payouts/states.py`), not the route | 4 |

In slice 1 an approved payout is entered with the CLI (`money-safe create-payout`).

`GET /v1/payouts/{id}` returns (`review_reason` says why a payout is in `manual_review`;
null otherwise):

```json
{
  "id": "6f1c…",
  "supplier_name": "CV Contoh Sinar Abadi",
  "amount": 10900000,
  "description": "CONTOH INV-001",
  "status": "succeeded",
  "review_reason": null,
  "drafted_by": "sari",
  "approved_by": "budi",
  "attempts": [
    {"attempt_number": 1, "reference_id": "6f1c…-1", "status": "succeeded", "provider_payout_id": "po-…"}
  ],
  "ledger_entries": [
    {"id": 1, "payout_id": "6f1c…", "attempt_number": 1, "event": "reserved",
     "description": "Payout sent: amount moved to clearing", "posted_at": "2026-12-26T10:43:23Z",
     "lines": [{"account_code": "utang_usaha", "debit": 10900000, "credit": 0},
               {"account_code": "kliring_payout", "debit": 0, "credit": 10900000}]}
  ]
}
```

### Suppliers (D23)

| Endpoint | What it does | Slice |
|---|---|---|
| `GET /v1/suppliers/{id}` | The supplier record | 4 |
| `POST /v1/suppliers/{id}/bank-changes` | Propose a new bank account, with its source attached | 4 |
| `POST /v1/bank-changes/{id}/callbacks` | The phone check, to the number already on file | 4 |
| `POST /v1/bank-changes/{id}/approvals` | Must be a different person; starts the 24-hour hold | 4 |

### Ledger and reconciliation (read only)

| Endpoint | What it does | Slice |
|---|---|---|
| `GET /v1/ledger/entries?payout_id=` | A payout's journal entries with their lines; `payout_id` is required | **1** |
| `GET /v1/ledger/balances` | Balance per account | 7 |
| `GET /v1/reconciliation/runs` | Nightly runs | 7 |
| `GET /v1/reconciliation/runs/{id}/mismatches` | One row per mismatch, classified | 7 |

### Housekeeping

| Endpoint | What it does | Slice |
|---|---|---|
| `GET /healthz` | The process is up | **1** |
| `GET /readyz` | It can reach Postgres; 503 if not | **1** |
| `GET /v1/me` | Who is signed in, and their roles | 4 |

## Agent tools (MCP, never public), slice 4

`read_document`, `get_supplier`, `find_purchase_order`, `find_delivery_note`,
`list_paid_invoices`, `draft_payout`. `draft_payout` only writes a draft, and takes no
account number (D26).

## Webhook, slice 1

`POST /webhooks/xendit/payouts`, the body being Xendit's v3 payout event:
`{"event": "v3_payout.succeeded", "business_id": …, "created": …, "data": <Payout>}`.

1. Verify `x-callback-token` with a constant-time compare. A missing or wrong token gets
   401; so does every request while `PROVIDER_CALLBACK_TOKEN` is unset.
2. Store the raw body once, de-duplicated on (provider payout id, status). 400 if the
   body isn't a payout event.
3. Return 200 at once.
4. After the response, queue the provider-event workflow for the stored event (slice 2;
   slice 1 only woke the payout workflow).

The request never changes a payout or the ledger. The provider-event workflow
(`app/payouts/event_workflow.py`) reads the attempt's payout from the provider itself and
checks it carries the attempt's `reference_id`, so a forged or stale event can't settle
anything. It applies the result through the state machine, then wakes the payout
workflow if it is still waiting:

- an event older than what is applied (FAILED after SUCCEEDED) is ignored;
- REVERSED after SUCCEEDED posts the reversal entry, even days later;
- an unknown status or failure code sends the payout to `manual_review`, never to
  success;
- an event for a reference we never sent stays stored for reconciliation (slice 7).

Event names are stored as sent, so a new one Xendit adds is kept, not refused.

## Fake bank (Xendit v3 shapes)

| Endpoint | What it does | Slice |
|---|---|---|
| `POST /v3/payouts` | Accept a payout; same key and body return the first one, same key with another body is 409 | **1** |
| `GET /v3/payouts/{id}` | The payout: ACCEPTED, REQUESTED, then its final status once the settle delay has passed | **1** |
| `GET /transactions?reference_id=` | The lookup that runs before any send or retry | **1** |
| Webhook to `FAKEBANK_CALLBACK_URL` | One event per status change Xendit notifies (succeeded, failed, reversed, rejected, pending compliance), delivered as the scenario says | **1**, 2 |
| `PUT /control/accounts/{account_number}` | Scenario control, internal only: how payouts to this account behave. 204 | **2** |

### Scenario control (internal only)

The fake bank is never published or proxied: it listens on the compose network only, and
so does this route. Tests and `ops/crash-demo.sh` call it; the app never does. The body
(`fakebank/scenarios.py: AccountSetup`):

```json
{
  "holder_name": "CV CONTOH SINAR ABADI",
  "scenarios": [
    {"final_status": "FAILED", "failure_code": "TEMPORARY_TRANSFER_ERROR"},
    {"final_status": "SUCCEEDED", "accept_fault": "none", "webhooks": "duplicate"}
  ]
}
```

- `holder_name`: the name the bank holds for the account. A payout naming anyone else
  fails with ACCOUNT_NAME_MISMATCH. Null accepts any name.
- `scenarios`: each new payout to the account takes the next one; the last repeats. A
  payout keeps its scenario for every retry of its `reference_id`.
  - `final_status`: the status it ends in; REVERSED means SUCCEEDED, then REVERSED. Any
    string works, so a test can send a status Xendit doesn't have.
  - `failure_code`: with FAILED.
  - `accept_fault`: `none`, `timeout_after_accept` (accepted, but the reply comes after the
    client's timeout) or `server_error` (500, nothing accepted). First request only.
  - `webhooks`: `on_time`, `late`, `duplicate` (three of each) or `out_of_order` (newest
    first).

Two failures need no scenario, because they follow from the payout itself: above Rp250
juta the payout goes by RTGS, and one sent after 14:00 WIB, at a weekend or on a date in
`FAKEBANK_HOLIDAYS` waits for the next business day (compressed to
`FAKEBANK_QUEUED_SETTLE_SECONDS`).

**Why `/transactions` and not `GET /v3/payouts?reference_id=`:** Xendit's v3 API has no
lookup of a payout by reference (checked 2026-12-26; v3 has create, get by id, cancel and
the webhook). The real way is the transactions API, filtered by `reference_id`. The fake
bank copies the real API so the same client works against both (D9). Whether a v3 payout's
transaction carries its `reference_id` is still unconfirmed (open question 9, slice 6).

## Conventions

- **Money** is integer rupiah in JSON.
- **State changes** lock the row and check the expected state; a conflict returns 409.
- **Errors** are `application/problem+json` and say what happened and what to do, for
  example `{"title": "Payout not found", "status": 404, "detail": "No payout has id …:
  check the id."}`. Code: `app/api/problems.py`.
- **Versioned paths** under `/v1`; FastAPI generates the OpenAPI docs.
- **Code layout:** thin route files in `app/api/routes/` (`payouts.py`, `ledger.py`,
  `webhooks.py`, `health.py` now; `packs.py`, `suppliers.py`, `reconcile.py` later). Logic
  lives in each area's service module (`app/payouts/service.py`, `app/ledger/service.py`,
  `app/providers/webhooks.py`), so tests can call it without HTTP.
