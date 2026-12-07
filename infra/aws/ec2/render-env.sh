#!/bin/bash
# Writes $ENV_FILE (root only, on a RAM disk) from the SSM parameters under /moviepilot/, plus the
# instance's own settings. Run at boot and before each deploy, so a changed secret is picked up.
source "$(dirname "$0")/lib.sh"
umask 077
mkdir -p "$(dirname "$ENV_FILE")"
aws ssm get-parameters-by-path --path /moviepilot/ --recursive --with-decryption --output json \
  | python3 "$(dirname "$0")/render_env.py" /moviepilot/ \
    "IMAGE_PREFIX=$IMAGE_PREFIX" "AWS_REGION=$AWS_REGION" "LOG_GROUP=$LOG_GROUP" "HOME=/root" \
    >"$ENV_FILE.new"
mv "$ENV_FILE.new" "$ENV_FILE"
log "Wrote $ENV_FILE"
