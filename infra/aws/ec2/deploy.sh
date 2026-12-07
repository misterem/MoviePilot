#!/bin/bash
# Run through SSM Run Command by infra/aws/release.sh (GitHub Actions after a merge to main), after
# that command has synced the new release files from S3; the images are already in ECR.
# Backs up, then moves every service to the new images.
source "$(dirname "$0")/lib.sh"

bash "$APP_DIR/infra/aws/ec2/render-env.sh"

if postgres_running; then
  bash "$APP_DIR/infra/aws/ec2/backup.sh" deploy >/dev/null
fi

registry=${IMAGE_PREFIX%%/*}
aws ecr get-login-password | docker login --username AWS --password-stdin "$registry" >/dev/null
compose pull --quiet
compose up -d --wait --wait-timeout 300 --remove-orphans
docker image prune -f >/dev/null
log "Deployed $(cat "$APP_DIR/VERSION" 2>/dev/null || echo 'unknown version')"
