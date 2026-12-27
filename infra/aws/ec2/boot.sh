#!/bin/bash
# Started by moviepilot.service at every boot. Brings the site up without manual steps.
source "$(dirname "$0")/lib.sh"
one_at_a_time

bash "$APP_DIR/infra/aws/ec2/render-env.sh"
# Before the containers start. Without them only the AI features fail, so the site goes on.
bash "$APP_DIR/infra/aws/ec2/bedrock-credentials.sh" || log "No Bedrock credentials; the timer tries again"

registry=${IMAGE_PREFIX%%/*}
if aws ecr get-login-password | docker login --username AWS --password-stdin "$registry" >/dev/null \
  && compose pull --quiet; then
  log "Pulled the latest images"
else
  log "Pull failed; starting the images already on disk"
fi

mkdir -p "$DATA_DIR/postgres"
model=$(bash "$APP_DIR/infra/aws/ec2/sync-model.sh")
compose up -d --wait postgres
# Asks the database, not the folder: Docker may have restarted the containers before this ran.
restore_if_empty

compose up -d --wait --wait-timeout 300 --remove-orphans
# Docker may have started the recommender before the new model was copied; it loads the model,
# and rebuilds the lists, only when it starts.
[[ "$model" != changed ]] || compose restart recommender
log "Site is up"
bash "$APP_DIR/infra/aws/ec2/backup.sh" boot >/dev/null || log "Boot backup failed"
