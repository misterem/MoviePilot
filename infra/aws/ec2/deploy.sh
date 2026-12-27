#!/bin/bash
# Run through SSM Run Command by infra/aws/release.sh (GitHub Actions after a merge to main), after
# that command has synced the new release files from S3; the images are already in ECR.
# Backs up, then moves every service to the new images.
source "$(dirname "$0")/lib.sh"
one_at_a_time

bash "$APP_DIR/infra/aws/ec2/render-env.sh"
# Before the containers start. Without them only the AI features fail, so the site goes on.
bash "$APP_DIR/infra/aws/ec2/bedrock-credentials.sh" || log "No Bedrock credentials; the timer tries again"

mkdir -p "$DATA_DIR/postgres"
model=$(bash "$APP_DIR/infra/aws/ec2/sync-model.sh")
compose up -d --wait postgres
# Usually a no-op. On a new stack whose first boot gave up before the first release existed, this
# is where the database is restored.
restore_if_empty
bash "$APP_DIR/infra/aws/ec2/backup.sh" deploy >/dev/null

registry=${IMAGE_PREFIX%%/*}
aws ecr get-login-password | docker login --username AWS --password-stdin "$registry" >/dev/null
compose pull --quiet
compose up -d --wait --wait-timeout 300 --remove-orphans
# The recommender loads a new model file at its start, and rebuilds the lists then.
[[ "$model" != changed ]] || compose restart recommender
docker image prune -f >/dev/null
log "Deployed $(cat "$APP_DIR/VERSION" 2>/dev/null || echo 'unknown version')"
