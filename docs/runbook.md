# Runbook

What to do when something goes wrong with payouts. One section per problem: how you
notice it, what to check, and what to do. The spec is
[05](planning/05-run-it-proof.md#runbook-docsrunbookmd).

Two things hold in every section:

- **Never edit the books.** Ledger entries are append-only. A mistake is fixed with a new
  entry, never by changing or deleting an old one.
- **Never send a payout again by hand.** The workflow finds an attempt the provider
  already has by its `reference_id` before sending, and sends with that same value as
  the idempotency key (`app/payouts/workflow.py`). A payout created outside the app has
  neither protection.

Nothing pages anyone yet. Each "how you notice" is a check to run, usually after the
nightly reconciliation (01:00 WIB). Commands run in the worker container:
`docker compose run --rm worker money-safe ...`. SQL runs with
`docker compose exec db psql -U money_safe money_safe`.

Some steps need a tool that isn't built yet. They say **Not built** and what to do
meanwhile.

## 1. A payout stuck in `submitted` or `in_flight`

**How you notice.** A payout's open attempt is older than its rail allows: BI-FAST
settles in about 15 minutes, and RTGS in about 2 hours, or the next business day when it
was sent after the 14:00 WIB cut-off.

```sql
SELECT p.id, p.status, a.reference_id, a.opened_at
FROM payouts p JOIN payout_attempts a ON a.payout_id = p.id AND a.status = 'open'
WHERE p.status IN ('submitted', 'in_flight') AND a.opened_at < now() - interval '2 hours'
ORDER BY a.opened_at;
```

The nightly run lists the same payouts as `late_status` once the provider has a final
status that the books don't.

**What to check.**
1. The provider's status page (status.xendit.co). Test mode follows Xendit's live bank
   status: on 2026-12-27, payouts to BCA stayed `ROUTING` for about three hours while
   BNI's settled in minutes ([incident](incidents/2026-12-27-test-mode-disruption.md)).
2. The payout at the provider: search the dashboard for the attempt's `reference_id`.

**What to do.**
- Usually nothing. The workflow keeps polling (every 10 seconds at first, then up to
  every 15 minutes) and a webhook ends the wait sooner. After 4 days
  (`PAYOUT_MAX_WAIT_SECONDS`) it moves the payout to `manual_review` on its own.
- If the provider shows a final status the payout hasn't caught up with, wait for the
  next poll. Applying the news twice is harmless: the state machine
  (`app/payouts/states.py`) ignores a move it has already made.
- A payout in `manual_review` waits for a person, with its money reserved in Kliring
  Payout. `review_reason` on `GET /v1/payouts/{id}` says why it stopped. Look the open
  attempt up at the provider by its `reference_id`, then record what you found (D35):

  ```
  POST /v1/payouts/{id}/reviews
  {"verdict": "succeeded" | "failed" | "retry", "reason": "what the provider showed"}
  ```

  - `succeeded`: the provider paid it. The reservation is settled.
  - `failed`: it wasn't paid and shouldn't be sent again. The reservation is released;
    the supplier is still owed.
  - `retry`: it wasn't paid and should go again. The reservation is released and a new
    attempt is sent with a new reference. **Only after confirming at the provider that
    the open attempt wasn't paid**: if it was, this pays twice, and the nightly run will
    show it as `duplicate_payout`.

  Only an approver may review, and never the payout's drafter. It is API only; the
  approval screen doesn't show it yet.

## 2. A reconciliation mismatch

**How you notice.** The nightly run prints and stores what differs:
`GET /v1/reconciliation/runs`, then `GET /v1/reconciliation/runs/{run_id}/mismatches`. To check
one day again: `money-safe reconcile --day 2026-12-28`. Running a day again is safe; it
is stored as a new run, so the history shows when a mismatch appeared and went away.

**What to do, by kind** (`MismatchKind`, `app/reconcile/tables.py`):

| Kind | What it means | What to do |
| --- | --- | --- |
| `late_status` | The provider has a final status the books haven't caught up with | Usually gone by the next run. If not, see section 1. |
| `duplicate_payout` | The provider paid one payout more than once | Confirm both transactions at the provider, then recover the second from the supplier. |
| `not_in_books` | Money left under a reference this app never sent | Find who sent it (a dashboard payout, another app on the key). Treat as a security incident until explained. |
| `missing_at_provider` | The books say paid; the provider has no such reference | Ask the provider with the reference and date. Don't pay again until they answer. |
| `amount_difference` | The provider's amount isn't the payout's | Compare with the approved payout; recover or top up through the provider. |
| `fee_difference` | A fee other than the agreed tariff | Check `PROVIDER_PAYOUT_FEE` against the contract, then raise it with the provider. |
| `booked_paid_but_failed` | The books say paid; the provider says failed | The supplier is still owed. Check the failure code before paying again. |
| `paid_but_booked_failed` | The provider paid; the books say failed | Don't pay again: the supplier has the money. |
| `reversal_not_booked` | The provider reversed a payout the books show as paid | The supplier is owed again. Confirm the return at the provider. |
| `status_mismatch`, `unknown_provider_status` | Any other disagreement, or a status this app doesn't know | Read the transaction at the provider and decide by hand. |

**Booking money to get back** (D39), for a `duplicate_payout` or an `amount_difference`
where the provider paid more. Never correct the original entry.

1. Confirm both transactions at the provider.
2. As an approver, book it: `POST /v1/recoveries` with
   `{"mismatch_id": …, "reason": "what you saw"}`. The amount comes from the finding.
3. Ask the supplier to send it back.
4. When it arrives in the bank account: `POST /v1/recoveries/{id}/repayments` with
   `{"note": "the bank line"}`. `GET /v1/recoveries` lists what is still owed
   (`received_at` empty).

One recovery covers an attempt, and it is repaid in full. A part payment, or netting
against the next invoice, is recorded outside the app.

## 3. Webhook token failures

**How you notice.** The webhook answers `401 Bad callback token`. Uvicorn's access log in
the app container shows the 401s on `POST /webhooks/xendit/payouts`.

**What to check.**
1. Whether `PROVIDER_CALLBACK_TOKEN` in `.env` matches the webhook verification token in
   the Xendit dashboard. A rotated token fails every webhook at once.
2. If the token matches, where the failures come from. A few from one address that
   isn't Xendit's look like someone probing the endpoint.

**What to do.**
- A rotated token: put the new one in `.env` and restart the app.
- Webhooks only make payouts finish sooner. While they fail, the workflow keeps polling,
  and the nightly reconciliation is the backstop, so no payout is lost.
- An empty `PROVIDER_CALLBACK_TOKEN` refuses every webhook on purpose, so a missing
  setting never leaves the endpoint open.

## 4. The cost cap is reached

**How you notice.** Packs wait with the reason `spending cap reached, back tomorrow`
(`SPENDING_CAP_REASON`, `app/spend/budget.py`). The monthly budget
(`MODEL_MONTHLY_BUDGET_USD`) is spent as a daily slice, so a busy morning pauses the
agent until midnight WIB, not for the rest of the month.

**What to check.** That the spend is real and not a loop:

```sql
SELECT pack_id, count(*) AS calls, sum(cost_microusd) / 1e6 AS usd
FROM model_calls WHERE called_at > now() - interval '1 day'
GROUP BY pack_id ORDER BY calls DESC;
```

A pack takes one call per document the code couldn't read, a handful at most. Dozens of
calls on one pack is a loop: stop the worker and look at that pack. The gateway also
limits the agent to 60 calls a minute and 2,000 a day.

**What to do.**
- Real spend: wait for tomorrow's slice, or raise `MODEL_MONTHLY_BUDGET_USD` and restart.
  This project's whole live budget is $2 (D18), so raising it is a decision, not a fix.
- Payouts already approved never call a model, so they keep running.

## 5. The provider is down or degraded

**How you notice.** Provider calls fail with timeouts, 5xx or `429 Too Many Requests`,
and status.xendit.co shows an incident.

**What happens on its own** (D34). Each payout's workflow waits the outage out: it asks
again after 10 seconds, then doubling up to every 15 minutes, for up to 4 days
(`PAYOUT_MAX_WAIT_SECONDS`). The waits are kept in Postgres by DBOS. Asking again is safe:
the workflow looks the reference up before sending, and sends with the same idempotency
key. Nothing is ever retried with a new key. When the provider is back, each payout
carries on by itself.

A payout still unsent after the budget, or one the provider refuses outright (a 4xx
other than 429), goes to `manual_review` with a reason starting "sending failed" or
"checking failed". Section 1 says how to take it out.

**What to do.**
- Stop approving payouts until the provider recovers; drafted payouts wait.
- An error that isn't the provider's (a bug, the database down mid-step) can still end a
  workflow in DBOS's `ERROR` status. List them with `dbos workflow list --status ERROR`
  (in the worker, with `-s` and the database URL), and fix the cause before anything
  else.

## 6. Restoring from a backup

`ops/backup/backup.sh` writes `backups/money-safe-<UTC time>.dump`, kept only if it
restores (D40; scheduling in [deploy.md](deploy.md#backups)). To restore:

1. Stop everything that uses the database, so no workflow resumes before the books are
   checked: `docker compose stop app worker` (and `tools`, if the agent runs).
2. Replace the database with the copy:

   ```bash
   docker compose exec -T db dropdb --force -U money_safe --maintenance-db=postgres money_safe
   docker compose exec -T db createdb -U money_safe money_safe
   docker compose exec -T db pg_restore --exit-on-error --no-owner --no-privileges \
     -U money_safe -d money_safe < backups/money-safe-<UTC time>.dump
   docker compose run --rm --no-deps migrate
   ```

3. Run `money-safe reconcile --day <date>` for every WIB day from the backup's date to
   today. Payouts the provider made after the backup show up as `not_in_books`: their
   payouts and entries are what the backup lost.
4. Rebuild those payouts from the provider's transactions before starting the worker.
5. Start the worker. A workflow that sent an attempt after the backup runs that step
   again, finds the attempt at the provider by its reference, and doesn't send it twice.

## 7. A bank-account change on hold

**How you notice.** A payout to the supplier is refused for 24 hours after the change
(`BANK_CHANGE_HOLD`, `app/payouts/approvals.py`), or a pack is flagged because a document
names another account (`bank_account_changed`, `other_account_named`) or asks for one
(`instruction_in_document`).

**What to do.**
1. Never take an account from a document. The payout's account always comes from the
   supplier record (D26).
2. Phone the supplier on the number in the record, never one from the letter or email.
3. Propose the change with its source: `POST /v1/suppliers/{supplier_id}/bank-changes`.
4. Record the call: `POST /v1/bank-changes/{change_id}/callbacks`. Approval is refused
   until it is recorded.
5. A second person approves: `POST /v1/bank-changes/{change_id}/approvals`. The proposer
   can't approve their own change.
6. Payouts to the supplier stay held for 24 hours after approval.
