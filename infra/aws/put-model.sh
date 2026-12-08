#!/bin/bash
# Run by hand after `docker compose run --rm train` saved a model (only if it beat v1): uploads it
# to S3. The instance copies it at its next boot or deploy (Actions → Deploy → Run workflow).
# Without an argument, uploads data/models/collaborative.npz. With --remove, takes it away: the
# site then works as v1 after its next boot or deploy.
set -euo pipefail
cd "$(dirname "$0")/../.."
export AWS_REGION=${AWS_REGION:-us-east-1}
BUCKET=$(aws cloudformation describe-stacks --stack-name "${STACK:-moviepilot}" \
  --query "Stacks[0].Outputs[?OutputKey=='BucketName'].OutputValue" --output text)
key="s3://$BUCKET/models/collaborative.npz"
if [[ "${1:-}" == --remove ]]; then
  aws s3 rm "$key"
  exit 0
fi
file=${1:-data/models/collaborative.npz}
[[ -f "$file" ]] || { echo "No model at $file: run docker compose run --rm train" >&2; exit 1; }
aws s3 cp --only-show-errors "$file" "$key"
echo "Uploaded $file to $key. Deploy again (or start the instance) to use it."
