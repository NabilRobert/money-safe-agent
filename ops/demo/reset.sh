#!/usr/bin/env bash
# The public demo's nightly reset (D25, D31): put the demo database back to the snapshot
# from make-snapshot.sh, so every visitor finds the same packs waiting. A scheduled job
# outside the app (host cron, docs/deploy.md); the app has no reset route or setting.
#
#   ops/demo/reset.sh [snapshot]    # default: ops/demo/demo-seed.dump
#
# Every service that holds a database connection is stopped first. The database is then
# dropped and restored whole, with DBOS's workflow tables (same database, `dbos` schema),
# so no workflow from the day survives to pay a payout that no longer exists. Migrations
# run after the restore, so a snapshot older than the code still comes up to date.
set -euo pipefail
cd "$(dirname "$0")/../.."

snapshot="${1:-ops/demo/demo-seed.dump}"
if [ ! -s "$snapshot" ]; then
  echo "No snapshot at $snapshot: make one with ops/demo/make-snapshot.sh and copy it here." >&2
  exit 1
fi

# The services connected to the database, or holding state about its payouts (the fake
# bank keeps its payouts in memory). The gateway holds neither, so it keeps running.
connected=()
for service in $(docker compose --profile agent ps --services --status running); do
  case "$service" in
    db | gateway) ;;
    *) connected+=("$service") ;;
  esac
done

echo "$(date -u +%FT%TZ) resetting the demo database from $snapshot"
if [ "${#connected[@]}" -gt 0 ]; then
  docker compose --profile agent stop "${connected[@]}"
fi

docker compose exec -T db dropdb --force --if-exists -U money_safe --maintenance-db=postgres money_safe
docker compose exec -T db createdb -U money_safe money_safe
docker compose exec -T db \
  pg_restore --exit-on-error --no-owner --no-privileges -U money_safe -d money_safe <"$snapshot"
docker compose run --rm --no-deps migrate

if [ "${#connected[@]}" -gt 0 ]; then
  docker compose --profile agent start "${connected[@]}"
fi
echo "$(date -u +%FT%TZ) demo database reset"
