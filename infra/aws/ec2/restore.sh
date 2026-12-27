#!/bin/bash
# Usage: restore.sh [--check] [backup key]   (default: the newest backup)
# Restores a backup over the live database, with the services stopped meanwhile.
# --check restores into a scratch database instead and compares its row counts with the live one,
# which is left alone.
source "$(dirname "$0")/lib.sh"
check=false
if [[ "${1:-}" == "--check" ]]; then check=true; shift; fi
key=${1:-}
[[ -n "$key" ]] || key=$(latest_backup)
[[ -n "$key" ]] || { log "No backup in s3://$BUCKET/backups/"; exit 1; }

tmp_dir="$DATA_DIR/tmp"
mkdir -p "$tmp_dir"
file=$(mktemp "$tmp_dir/restore.XXXXXX")
sql=$(mktemp "$tmp_dir/restore.XXXXXX")
trap 'rm -f "$file" "$sql"' EXIT
aws s3 cp --only-show-errors "s3://$BUCKET/$key" "$file"
log "Restoring $key"

# Exact row count per table of the four service schemas.
COUNTS="SELECT table_schema || '.' || table_name, (xpath('/row/c/text()', query_to_xml(
  format('SELECT count(*) AS c FROM %I.%I', table_schema, table_name), false, true, '')))[1]
  FROM information_schema.tables
  WHERE table_schema IN ('users_ratings', 'catalog', 'recommender', 'ai')
    AND table_type = 'BASE TABLE' ORDER BY 1"

# Schemas, tables and grants come from the dump; roles and the vector extension from init.sh. The
# schemas go first with all that is in them (not pg_restore --clean, which drops only what the dump
# knows, and so fails on a table added since). One transaction: if it fails, nothing has changed.
restore_into() {
  pg pg_restore -f - <"$file" >"$sql"   # complete before psql starts
  { echo 'DROP SCHEMA IF EXISTS users_ratings, catalog, recommender, ai CASCADE;'; cat "$sql"; } \
    | pg psql -X -q -U postgres -d "$1" -v ON_ERROR_STOP=1 --single-transaction -o /dev/null
}

if $check; then
  target=restore_check
  pg psql -v ON_ERROR_STOP=1 -U postgres -d "$DB" -qc "DROP DATABASE IF EXISTS $target" \
    -c "CREATE DATABASE $target"
  pg psql -v ON_ERROR_STOP=1 -U postgres -d "$target" -qc 'CREATE EXTENSION vector'
  restore_into "$target"
  restored=$(pg psql -U postgres -d "$target" -AtF ' ' -c "$COUNTS")
  live=$(pg psql -U postgres -d "$DB" -AtF ' ' -c "$COUNTS")
  pg psql -U postgres -d "$DB" -qc "DROP DATABASE $target"
  echo "$restored"
  if [[ "$restored" == "$live" ]]; then
    log "Check passed: every table has the same row count as the live database"
  else
    log "Row counts differ from the live database (expected if it changed since the backup):"
    diff <(echo "$live") <(echo "$restored") >&2 || true
  fi
  exit 0
fi

app_services stop
# Whatever happens, the services start again: a failed restore leaves the old data in place
# (one transaction), and a stopped site helps nobody.
trap 'rm -f "$file" "$sql"; app_services up -d --wait || log "Could not start the services again"' EXIT
restore_into "$DB"
log "Restored $key"
