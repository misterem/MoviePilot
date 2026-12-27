#!/bin/bash
# Builds and ships a release; GitHub Actions runs it after a merge to main, and it can be run by
# hand: AWS_PROFILE=moviepilot-lab infra/aws/release.sh (from a feature branch, to try it on AWS).
# Needs Docker with buildx, on an ARM machine or with QEMU.
#  1. ARM images → ECR, tagged with the commit and "latest"
#  2. release files (compose files, scripts) → s3://<bucket>/release/
#  3. the OMDB Lambda → the new image (once the stack has it)
#  4. if the instance is running: deploy.sh through SSM Run Command. If it is stopped: nothing; its
#     next boot pulls "latest" and the release files.
#  5. the UI build → the web bucket behind CloudFront (once the stack has it), after the services,
#     so the new UI does not call an API that is not there yet.
set -euo pipefail
cd "$(dirname "$0")/../.."
source infra/aws/common.sh
name_the_account
version=${GITHUB_SHA:-$(git rev-parse HEAD)}
version=${version:0:12}

bucket=$(output BucketName)
instance=$(output InstanceId)
registry=$(output Registry)
[[ -n "$bucket" ]] || { echo "Create the stack first; see the README" >&2; exit 1; }
function=$(output OmdbFunctionName)
web_bucket=$(output WebBucketName)
distribution=$(output DistributionId)

aws ecr get-login-password | docker login --username AWS --password-stdin "$registry"

# The UI build and the release files are put together in temporary folders, removed on any exit.
ui=$(mktemp -d)
staging=$(mktemp -d)
trap 'rm -rf "$staging" "$ui"' EXIT

build() {  # name, then docker build arguments
  local name=$1; shift
  echo "::group::image $name"
  # No provenance or SBOM: Lambda accepts only plain single-platform images.
  docker buildx build --platform linux/arm64 --provenance=false --sbom=false --push \
    -t "$registry/moviepilot/$name:$version" -t "$registry/moviepilot/$name:latest" "$@"
  echo "::endgroup::"
}
for service in users-ratings catalog recommender ai; do
  build "$service" -f services/Dockerfile --build-arg "SERVICE=$service" .
done
docker buildx build --platform linux/arm64 --target dist --build-arg "VERSION=$version" \
  --output "type=local,dest=$ui" web
build omdb-enricher -f jobs/omdb-enricher/Dockerfile.lambda .

mkdir -p "$staging/infra/postgres" "$staging/infra/aws/ec2"
cp compose.yaml "$staging/"
cp infra/postgres/init.sh infra/postgres/refresh-collation.sql "$staging/infra/postgres/"
cp infra/aws/compose.prod.yaml "$staging/infra/aws/"
cp infra/aws/ec2/*.sh infra/aws/ec2/*.py "$staging/infra/aws/ec2/"
echo "$version" >"$staging/VERSION"
aws s3 sync --only-show-errors --delete "$staging/" "s3://$bucket/release/"
echo "Release files $version uploaded"

if [[ -n "$function" ]]; then
  aws lambda update-function-code --function-name "$function" \
    --image-uri "$registry/moviepilot/omdb-enricher:$version" --output text --query LastUpdateStatus
  aws lambda wait function-updated-v2 --function-name "$function"
  echo "Lambda $function now runs $version"
fi

# The UI in S3. Built files have a new name in every release: cached for a year, and the old ones
# stay for pages still open on them. index.html is checked on every visit and refreshed at the edge.
publish_ui() {
  [[ -n "$web_bucket" ]] || return 0
  aws s3 sync --only-show-errors "$ui/assets/" "s3://$web_bucket/assets/" \
    --cache-control "public, max-age=31536000, immutable"
  aws s3 sync --only-show-errors --delete "$ui/" "s3://$web_bucket/" \
    --exclude "assets/*" --exclude index.html --cache-control "public, max-age=300"
  aws s3 cp --only-show-errors "$ui/index.html" "s3://$web_bucket/index.html" \
    --cache-control "no-cache"
  aws cloudfront create-invalidation --distribution-id "$distribution" --paths /index.html \
    --query Invalidation.Id --output text >/dev/null
  echo "UI $version uploaded to s3://$web_bucket"
}

state=$(aws ec2 describe-instances --instance-ids "$instance" \
  --query 'Reservations[0].Instances[0].State.Name' --output text)
if [[ "$state" != running ]]; then
  publish_ui
  echo "::notice::The instance is $state. Its next boot runs $version."
  exit 0
fi

# $BUCKET is expanded on the instance, from its /etc/moviepilot/config.
# shellcheck disable=SC2016
run_on_instance "deploy $version" 900 '["set -euo pipefail",". /etc/moviepilot/config","aws s3 sync --only-show-errors --delete --exact-timestamps s3://$BUCKET/release/ /opt/moviepilot/","bash /opt/moviepilot/infra/aws/ec2/deploy.sh"]' \
  || { echo "::error::The deploy failed"; exit 1; }
publish_ui
echo "Deployed $version"
