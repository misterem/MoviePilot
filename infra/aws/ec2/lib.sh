# shellcheck shell=bash disable=SC2034  # the variables are used by the scripts that source it
# Shared by the scripts on EC2. Sourced, not run.
# /etc/moviepilot/config is written once by the instance's user data (CloudFormation): BUCKET,
# AWS_REGION, IMAGE_PREFIX, LOG_GROUP. Nothing secret.
set -euo pipefail

CONFIG=${MOVIEPILOT_CONFIG:-/etc/moviepilot/config}
# shellcheck source=/dev/null
[[ -f "$CONFIG" ]] && source "$CONFIG"
: "${BUCKET:?BUCKET is not set (see $CONFIG)}"
export AWS_REGION=${AWS_REGION:-us-east-1}

APP_DIR=${APP_DIR:-/opt/moviepilot}
ENV_FILE=${ENV_FILE:-/run/moviepilot/.env}
DATA_DIR=${DATA_DIR:-/mnt/data}
DB=moviepilot

log() { echo "[$(date -u +%H:%M:%S)] $*" >&2; }

compose() {
  docker compose --project-name moviepilot --project-directory "$APP_DIR" \
    -f "$APP_DIR/compose.yaml" -f "$APP_DIR/infra/aws/compose.prod.yaml" \
    --env-file "$ENV_FILE" "$@"
}

# Runs a command in the Postgres container. Tests point PG_CONTAINER at a throwaway container.
pg() {
  if [[ -n "${PG_CONTAINER:-}" ]]; then
    docker exec -i "$PG_CONTAINER" "$@"
  else
    compose exec -T postgres "$@"
  fi
}

postgres_running() {
  [[ -n "${PG_CONTAINER:-}" ]] || [[ -n "$(compose ps -q --status running postgres 2>/dev/null)" ]]
}

# The services that use the database. Stopped around a restore; tests have none.
app_services() {
  [[ -n "${PG_CONTAINER:-}" ]] || compose "$@" users-ratings catalog recommender ai
}

# 't' when catalog has no movies (or no movies table yet). The table is only read when it exists:
# a plain query on a missing table fails before it runs.
EMPTY_DB="SELECT CASE WHEN to_regclass('catalog.movies') IS NULL THEN true ELSE (xpath('/row/e/text()',
  query_to_xml('SELECT NOT EXISTS (SELECT FROM catalog.movies) AS e', false, true, '')))[1]::text::boolean END"

latest_backup() {
  # shellcheck disable=SC2016  # a JMESPath literal, not a shell expression
  aws s3api list-objects-v2 --bucket "$BUCKET" --prefix backups/ \
    --query 'sort_by(Contents || `[]`, &Key)[-1].Key' --output text | grep -v '^None$' || true
}
