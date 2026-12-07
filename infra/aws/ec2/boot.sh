#!/bin/bash
# Started by moviepilot.service at every boot. Brings the site up without manual steps.
source "$(dirname "$0")/lib.sh"

bash "$APP_DIR/infra/aws/ec2/render-env.sh"

registry=${IMAGE_PREFIX%%/*}
if aws ecr get-login-password | docker login --username AWS --password-stdin "$registry" >/dev/null \
  && compose pull --quiet; then
  log "Pulled the latest images"
else
  log "Pull failed; starting the images already on disk"
fi

mkdir -p "$DATA_DIR/postgres" "$DATA_DIR/caddy"
compose up -d --wait postgres
# No movies means a new data volume (or a lost database): bring back the newest backup. Asking the
# database, not the folder, also covers services that Docker restarted before this script ran.
if [[ "$(pg psql -U postgres -d "$DB" -Atc "$EMPTY_DB")" == t ]]; then
  if [[ -n "$(latest_backup)" ]]; then
    log "Empty database: restoring the newest backup"
    bash "$APP_DIR/infra/aws/ec2/restore.sh"
  else
    log "Empty database and no backup: starting empty"
  fi
fi

compose up -d --wait --wait-timeout 300 --remove-orphans
log "Site is up"
bash "$APP_DIR/infra/aws/ec2/backup.sh" boot >/dev/null || log "Boot backup failed"
