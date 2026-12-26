#!/usr/bin/env bash
# Crash demo (slice 2): kill the worker in the middle of a payout, start it again, and
# show the payout was paid once. A local ops action on this machine's compose stack,
# never the server and never an app route. Synthetic data only.
#
#   ops/crash-demo.sh
#
# The fake bank is recreated with a slow settle (CRASH_DEMO_SETTLE_SECONDS, 20 by
# default) so there is time to kill the worker between "submitted" and "succeeded".
set -euo pipefail
cd "$(dirname "$0")/.."

settle_seconds="${CRASH_DEMO_SETTLE_SECONDS:-20}"
wait_limit_seconds=$((settle_seconds + 60))

payout_status() {
  # The payout's own status is the first "status" in /v1/payouts/{id}.
  curl -fsS "$api/v1/payouts/$1" | grep -o '"status":"[a-z_]*"' | head -1 | cut -d'"' -f4
}

wait_for_status() {
  local payout_id="$1" wanted="$2" waited=0
  until [ "$(payout_status "$payout_id")" = "$wanted" ]; do
    if [ "$waited" -ge "$wait_limit_seconds" ]; then
      echo "Payout $payout_id never reached $wanted: check 'docker compose logs worker'." >&2
      exit 1
    fi
    sleep 1
    waited=$((waited + 1))
  done
}

echo "Starting the stack with a ${settle_seconds}s settle at the fake bank..."
FAKEBANK_SETTLE_AFTER_SECONDS="$settle_seconds" docker compose up -d --wait app worker fakebank
api="http://$(docker compose port app 8000)"

payout_id="$(
  docker compose exec -T worker money-safe create-payout \
    --supplier-name "CV Contoh Sinar Abadi" --bank-bic CENAIDJA \
    --account-number 0000123456 --account-holder-name "CV CONTOH SINAR ABADI" \
    --amount 10900000 --description "CONTOH crash demo" \
    --drafted-by sari --approved-by budi |
    sed -n 's/^Payout \([0-9a-f-]*\) queued.*/\1/p'
)"
echo "Payout $payout_id queued."

wait_for_status "$payout_id" submitted
echo "Submitted to the fake bank. Killing the worker now (SIGKILL)."
docker compose kill worker
sleep 3
echo "Status while the worker is down: $(payout_status "$payout_id")"

docker compose start worker
echo "Worker started again; DBOS resumes the payout from its last saved step."
wait_for_status "$payout_id" succeeded

echo "Payout $payout_id succeeded. Its ledger entries:"
curl -fsS "$api/v1/ledger/entries?payout_id=$payout_id" | grep -o '"event":"[a-z]*"'
echo "Expected exactly one reserved and one settled entry: paid once."
