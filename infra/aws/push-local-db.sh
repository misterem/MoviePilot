#!/bin/bash
# Run once, by hand: copies the database of the local compose stack (running) to S3 as the newest
# backup. A new instance restores it on its first boot. If the site already has data, restore it
# there with:  infra/aws/ec2/restore.sh  (through SSM; see the README).
set -euo pipefail
cd "$(dirname "$0")/../.."
export AWS_REGION=${AWS_REGION:-us-east-1}
BUCKET=$(aws cloudformation describe-stacks --stack-name "${STACK:-moviepilot}" \
  --query "Stacks[0].Outputs[?OutputKey=='BucketName'].OutputValue" --output text)
export BUCKET
PG_CONTAINER=$(docker compose ps -q postgres)
[[ -n "$PG_CONTAINER" ]] || { echo "Start the local stack first: docker compose up -d" >&2; exit 1; }
export PG_CONTAINER MOVIEPILOT_CONFIG=/nonexistent
DATA_DIR=$(mktemp -d)
export DATA_DIR
trap 'rm -rf "$DATA_DIR"' EXIT
infra/aws/ec2/backup.sh local
echo "Now stop running the OMDB job locally: the Lambda spends the same key's daily calls."
