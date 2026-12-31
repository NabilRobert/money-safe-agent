#!/usr/bin/env bash
# Back up the stack's database (ledger, payouts and DBOS's workflows, one database), and
# keep the copy only if it restores (docs/runbook.md, section 6). A scheduled job outside
# the app (host cron, docs/deploy.md).
#
#   ops/backup/backup.sh            # writes backups/money-safe-<UTC time>.dump
#
# BACKUP_DIR and BACKUP_KEEP_DAYS change where the copies go and for how long.
set -euo pipefail
cd "$(dirname "$0")/../.."

backup_dir="${BACKUP_DIR:-backups}"
keep_days="${BACKUP_KEEP_DAYS:-14}"
umask 077 # The dump holds names and account numbers.
mkdir -p "$backup_dir"
file="$backup_dir/money-safe-$(date -u +%Y%m%dT%H%M%SZ).dump"
trap 'rm -f "$file.part"' EXIT

# </dev/null: without it `exec` would read whatever stdin the caller has.
docker compose exec -T db pg_dump -U money_safe -d money_safe -Fc </dev/null >"$file.part"

# A dump nobody has restored is not a backup: restore it into a scratch database.
docker compose exec -T db dropdb -U money_safe --if-exists restore_check </dev/null
docker compose exec -T db createdb -U money_safe restore_check </dev/null
docker compose exec -T db \
  pg_restore --exit-on-error --no-owner --no-privileges -U money_safe -d restore_check <"$file.part"
docker compose exec -T db dropdb -U money_safe restore_check </dev/null

mv "$file.part" "$file"
find "$backup_dir" -name 'money-safe-*.dump' -mtime +"$keep_days" -delete
echo "$(date -u +%FT%TZ) backed up to $file"
