#!/bin/bash
# Usage: backup.sh <reason>   e.g. boot, deploy, timer, local
# pg_dump of the whole database to s3://$BUCKET/backups/<UTC time>-<reason>.dump. The dump is
# written to disk and checked before upload, so a failed dump never becomes the newest backup.
source "$(dirname "$0")/lib.sh"
reason=${1:?usage: backup.sh <reason>}

# A database without movies is a new or lost one: its dump must never become the newest backup.
if database_is_empty; then
  log "Skipped the backup: the database has no movies"
  exit 0
fi

tmp_dir="$DATA_DIR/tmp"
mkdir -p "$tmp_dir"
file=$(mktemp "$tmp_dir/backup.XXXXXX")
trap 'rm -f "$file"' EXIT

pg pg_dump -U postgres -d "$DB" --format=custom >"$file"
pg pg_restore --list <"$file" >/dev/null   # readable and complete
key="backups/$(date -u +%Y-%m-%dT%H-%M-%SZ)-$reason.dump"
aws s3 cp --only-show-errors "$file" "s3://$BUCKET/$key"
log "Backup $key ($(du -h "$file" | cut -f1))"
echo "$key"
