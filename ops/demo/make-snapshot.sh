#!/usr/bin/env bash
# Make the public demo's snapshot (D25, D31): a throwaway Postgres, migrated, seeded with
# the demo accounts and packs (docgen/demo.py), dumped to ops/demo/demo-seed.dump. Runs on
# a dev machine, because seeding renders documents; the server only restores the dump.
#
#   DEMO_ACCOUNTS='[...]' ops/demo/make-snapshot.sh    # the same value as the server's .env
#
# The dump is git-ignored (*.dump). Synthetic data only.
set -euo pipefail
cd "$(dirname "$0")/../.."

if [ -z "${DEMO_ACCOUNTS:-}" ]; then
  echo "DEMO_ACCOUNTS is not set: export the same JSON the server's .env has (.env.example)." >&2
  exit 1
fi

snapshot="ops/demo/demo-seed.dump"
partial="ops/demo/demo-seed.partial.dump"
project="money-safe-demo-seed"
password="$(openssl rand -hex 24)"
seed_compose=(docker compose -p "$project" -f compose.yaml -f ops/demo/seed.compose.yaml)
# compose.yaml requires the first two for every service; the seed database needs only the
# first. `money-safe migrate` reads the app settings, which require a provider key.
export POSTGRES_PASSWORD="$password" PROVIDER_CALLBACK_TOKEN=unused-by-the-seed
export PROVIDER_SECRET_KEY=xnd_development_fakebank

# The rendered packs are only needed until they are in the database.
render_dir="$(mktemp -d)"

clean_up() {
  "${seed_compose[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || true
  rm -rf "$render_dir"
}
trap clean_up EXIT

echo "Starting a throwaway Postgres ($project)..."
"${seed_compose[@]}" up -d --wait db
port="$("${seed_compose[@]}" port db 5432 | cut -d: -f2)"
export DATABASE_URL="postgresql+psycopg://money_safe:$password@127.0.0.1:$port/money_safe"

# WeasyPrint needs Homebrew's Pango on macOS (docs/generator.md).
env_file=()
if [ "$(uname)" = "Darwin" ]; then
  env_file=(--env-file docgen/macos.env)
fi

uv run money-safe migrate
# The ${a[@]+...} form: macOS's bash 3.2 calls an empty array unbound under `set -u`.
uv run ${env_file[@]+"${env_file[@]}"} money-safe-docgen seed-demo --out "$render_dir"

# Into a temporary file first, so a failed dump never leaves a truncated snapshot behind.
"${seed_compose[@]}" exec -T db \
  pg_dump --format=custom --no-owner --no-privileges -U money_safe money_safe >"$partial"
mv "$partial" "$snapshot"
echo "Wrote $snapshot. Copy it to the server's ops/demo/ (docs/deploy.md, 'The public demo')."
