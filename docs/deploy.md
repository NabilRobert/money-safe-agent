# Deploying

The stack runs with Docker Compose on one small shared server, behind the reverse proxy
already running there (D17). Nothing in this repo names the server. `payouts.example.com`
stands for the real name.

The public demo pays the fake bank only. Xendit test mode is run from a laptop (D17).

## What is reachable

| Part | Reachable from | How |
|---|---|---|
| API and provider webhook | the internet, HTTPS only | the server's reverse proxy → `APP_PUBLISH`; the webhook checks `x-callback-token` |
| Worker | nowhere | it reads the queue in Postgres and calls the fake bank |
| Fake bank | the compose network only | `http://fakebank:8100` |
| Postgres | the compose network only | `db:5432` |

`APP_PUBLISH` is `127.0.0.1:8020` by default. When the reverse proxy runs in a container,
set it to the Docker bridge's address and a free port instead, so the proxy can reach it
and the internet can't.

## First deploy

1. **A name.** Point `payouts.example.com` at the server.
2. **The code.** Clone the repo on the server.
3. **The secrets.** `cp .env.example .env`, `chmod 600 .env`, then set `POSTGRES_PASSWORD`
   and `PROVIDER_CALLBACK_TOKEN` (each from `openssl rand -hex 24`) and `APP_PUBLISH`.
   Never paste a secret into a chat or a commit. Delete the last three lines of `.env`;
   they are for running outside Docker.
4. **Start it.**

   ```bash
   docker compose up -d --build
   ```

   ```bash
   docker compose ps -a
   ```

   `migrate` should show "Exited (0)", `app` "healthy", and the rest "running". Check memory
   with `docker stats --no-stream` against the `mem_limit` in `compose.yaml` (about 255 MB
   in all when idle, measured on 2026-12-26).
5. **HTTPS.** Add `ops/Caddyfile.example`'s block to the reverse proxy's configuration,
   with `APP_PUBLISH` as the upstream. Validate the configuration, then reload the proxy;
   don't restart it.
6. **Check it.** `curl https://payouts.example.com/readyz` answers `{"status":"ready"}`.
   Then run one payout as in the README and open `/v1/payouts/<id>`.

## Updating

```bash
git pull && docker compose up -d --build
```

`migrate` runs first on every start, and the API and worker wait for it. A payout that is
mid-flight carries on after the update: the new worker resumes it, because the workflow
version (`WORKFLOW_VERSION`, 1 by default) is pinned rather than a hash of the code.

The worker also runs the nightly reconciliation at 01:00 WIB (D33), on a DBOS schedule it
sets each time it starts. A night it was down for runs when it starts again. Re-check a
day, or look at its result, with
`docker compose exec worker money-safe reconcile --day 2026-12-27`; re-running a day books
nothing twice. On the public demo, the nightly reset also clears the night's run.

### When the workflows' steps change: drain, then bump

DBOS resumes a started workflow only on a worker of the same version, and replays its
saved steps in order. An update that adds, removes or reorders steps in
`app/payouts/workflow.py` or `event_workflow.py` must therefore not meet a workflow
started by the old code:

1. Stop new work: `docker compose stop app` (no new payouts or webhooks; Xendit retries
   webhooks for a day, so none are lost).
2. Let the worker finish what it started. `docker compose exec worker money-safe
   pending-workflows` lists unfinished workflows per version; wait until the current
   version shows none. Workflows shown as "any" are queued but not started, and any
   version may run them.
3. Deploy with `WORKFLOW_VERSION` raised by one in `.env`, then
   `docker compose up -d --build`.

A payout that can't finish, such as an RTGS payout queued over a holiday, can wait up to
`PAYOUT_MAX_WAIT_SECONDS`. If the bump can't wait that long, leave the old worker running
beside the new one until its version drains.

## Backups

`ops/backup/backup.sh` dumps the database (ledger, payouts and DBOS's workflows), restores
the dump into a scratch database to prove it works, and deletes copies older than 14 days
(D40). Run it nightly from the host's crontab, before the 01:00 WIB reconciliation:

```
30 0 * * * cd /path/to/money-safe-agent && ops/backup/backup.sh >> backups/backup.log 2>&1
```

Make the folder first (`mkdir -m 700 backups`); the crontab's times are the server's, so
convert from WIB. The copies hold names and account numbers, and stay on this server: a
lost disk loses them too. Restoring is in [runbook.md](runbook.md#6-restoring-from-a-backup).
The public demo needs none: its nightly reset rebuilds it from a snapshot.

## The public demo

The demo is the same stack with two demo accounts and a nightly reset (D25, D31). Do this
after the first deploy, once.

1. **The accounts.** In the server's `.env`, set `DEMO_ACCOUNTS` as in `.env.example`, with
   a password from `openssl rand -hex 8` for each. They are shown on the sign-in page, so
   use them nowhere else. Then `docker compose up -d --build`, so the page lists them.
2. **The snapshot.** On a dev machine (it renders documents), with the same value:

   ```bash
   DEMO_ACCOUNTS='...' ops/demo/make-snapshot.sh
   ```

   Copy `ops/demo/demo-seed.dump` to the same path on the server.
3. **The first reset.** On the server, `ops/demo/reset.sh`. Then sign in as Budi and check
   that the six packs are waiting.
4. **Every night.** A crontab line for the user that runs Docker, with the repo's path on
   the server in place of `/path/to/money-safe-agent`:

   ```
   0 3 * * * /path/to/money-safe-agent/ops/demo/reset.sh >> /path/to/money-safe-agent/ops/demo/reset.log 2>&1
   ```

   The reset stops the API, worker and fake bank for a few seconds. Visitors are signed
   out, and anything they approved or uploaded is gone.

Make a new snapshot after changing `DEMO_CASES` (`docgen/demo.py`), `DEMO_ACCOUNTS` or the
password settings in `app/people/auth.py`. A snapshot older than the code is fine
otherwise: the reset runs the migrations after restoring it.

## Stopping

`docker compose down` keeps the database volume; `docker compose down -v` deletes it.
