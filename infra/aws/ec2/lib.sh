# shellcheck shell=bash disable=SC2034  # the variables are used by the scripts that source it
# Shared by the scripts on EC2. Sourced, not run.
# /etc/moviepilot/config is written once by the instance's user data (CloudFormation): BUCKET,
# AWS_REGION, IMAGE_PREFIX, LOG_GROUP, ENVIRONMENT (live or lab), BEDROCK_ROLE_ARN. Nothing secret.
set -euo pipefail

CONFIG=${MOVIEPILOT_CONFIG:-/etc/moviepilot/config}
# shellcheck source=/dev/null
[[ -f "$CONFIG" ]] && source "$CONFIG"
: "${BUCKET:?BUCKET is not set (see $CONFIG)}"
export AWS_REGION=${AWS_REGION:-us-east-1}

APP_DIR=${APP_DIR:-/opt/moviepilot}
ENV_FILE=${ENV_FILE:-/run/moviepilot/.env}
DATA_DIR=${DATA_DIR:-/mnt/data}
BEDROCK_DIR=${BEDROCK_DIR:-/run/moviepilot/bedrock}
DB=moviepilot

log() { echo "[$(date -u +%H:%M:%S)] $*" >&2; }

# Reports a number to CloudWatch, for the alarms of the live site: metric <name> <value>. Never
# fails: an alarm notices when nothing arrives.
metric() {
  [[ "${ENVIRONMENT:-}" == live ]] || return 0
  aws cloudwatch put-metric-data --namespace MoviePilot --metric-name "$1" --value "$2" \
    || log "Could not report $1"
}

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

# Boot (which retries for a while) and deploy must not run at the same time: both may restore. The
# second one waits. Held until the script ends.
one_at_a_time() {
  exec 9>/run/moviepilot.lock
  flock 9
}

# The services that use the database, stopped around a restore. Tests set it empty.
APP_SERVICES=${APP_SERVICES-users-ratings catalog recommender ai}
app_services() {
  # shellcheck disable=SC2086  # a list of names
  [[ -z "$APP_SERVICES" ]] || compose "$@" $APP_SERVICES
}

# 't' when catalog has no movies (or no movies table yet). The table is only read when it exists:
# a plain query on a missing table fails before it runs.
EMPTY_DB="SELECT CASE WHEN to_regclass('catalog.movies') IS NULL THEN true ELSE (xpath('/row/e/text()',
  query_to_xml('SELECT NOT EXISTS (SELECT FROM catalog.movies) AS e', false, true, '')))[1]::text::boolean END"

# The newest backup's key; empty if there is none. Fails if S3 cannot be asked: "no answer" must
# never be taken for "no backup", or a new volume would start empty and overwrite the backups.
latest_backup() {
  local key
  # shellcheck disable=SC2016  # a JMESPath literal, not a shell expression
  key=$(aws s3api list-objects-v2 --bucket "$BUCKET" --prefix backups/ \
    --query 'sort_by(Contents || `[]`, &Key)[-1].Key' --output text) \
    || { log "Cannot list backups in s3://$BUCKET/backups/"; return 1; }
  [[ "$key" == None ]] && key=""
  echo "$key"
}

database_is_empty() {
  [[ "$(pg psql -U postgres -d "$DB" -Atc "$EMPTY_DB")" == t ]]
}

# Boot and deploy both run this with Postgres up: a database without movies (a new data volume,
# or a new stack whose first release came after the boot gave up) gets the newest backup. Fails if
# S3 cannot be asked, rather than carrying on with an empty site.
restore_if_empty() {
  database_is_empty || return 0
  local latest
  latest=$(latest_backup)
  if [[ -n "$latest" ]]; then
    log "Empty database: restoring $latest"
    bash "$(dirname "${BASH_SOURCE[0]}")/restore.sh" "$latest"
  else
    log "Empty database and no backup: starting empty"
  fi
}

