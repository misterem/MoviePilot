#!/bin/bash
# Run once per account, by hand (AWS_PROFILE=moviepilot-live infra/aws/put-secrets.sh): creates the
# SSM parameters the site reads at boot (/moviepilot/*). Passwords and secrets are generated; you
# are asked for the rest, without echo. Existing parameters are left alone, so it is safe to run
# again; --replace NAME makes or asks for a new value for one (not for database passwords).
set -euo pipefail
source "$(dirname "$0")/common.sh"
name_the_account
replace=${2:-}
[[ "${1:-}" == "--replace" ]] || replace=""
case "$replace" in
  POSTGRES_PASSWORD | *_DB_PASSWORD)
    # The Postgres roles keep their password: init.sh sets it only on an empty data volume.
    echo "Refusing to replace $replace: the database would keep the old password. Change it in" >&2
    echo "Postgres first (ALTER ROLE ... PASSWORD), then in SSM; see the README." >&2
    exit 1 ;;
esac

exists() {
  [[ "$1" != "$replace" ]] && aws ssm get-parameter --name "/moviepilot/$1" >/dev/null 2>&1
}

put() {  # name, type; the value comes on stdin, so it never shows in the process list
  local request
  request=$(umask 077 && mktemp)  # readable only by you; the AWS CLI cannot read /dev/stdin
  python3 -c 'import json, sys; print(json.dumps({"Name": "/moviepilot/" + sys.argv[1],
    "Type": sys.argv[2], "Value": sys.stdin.read().rstrip("\n"), "Overwrite": True}))' "$1" "$2" \
    >"$request"
  aws ssm put-parameter --cli-input-json "file://$request" >/dev/null || { rm -f "$request"; return 1; }
  rm -f "$request"
  echo "  set /moviepilot/$1"
}

# Random hex: safe inside DATABASE_URL and the .env file.
for name in POSTGRES_PASSWORD USERS_RATINGS_DB_PASSWORD CATALOG_DB_PASSWORD \
  RECOMMENDER_DB_PASSWORD AI_DB_PASSWORD JWT_SECRET INTERNAL_SECRET ENRICHER_SECRET; do
  if exists "$name"; then echo "  kept /moviepilot/$name"; else openssl rand -hex 32 | put "$name" SecureString; fi
done
# CloudFront sends it to the services; CloudFormation reads it into the distribution, and can read
# only a plain String there. Anyone who can read the distribution sees it anyway.
if exists ORIGIN_SECRET; then echo "  kept /moviepilot/ORIGIN_SECRET"; else openssl rand -hex 32 | put ORIGIN_SECRET String; fi

ask() {  # name, type, prompt
  if exists "$1"; then echo "  kept /moviepilot/$1"; return; fi
  local value
  read -rsp "$3: " value; echo
  if [[ -z "$value" ]]; then echo "  skipped $1 (empty)"; return; fi
  printf '%s' "$value" | put "$1" "$2"
}
ask SITE_ADDRESS String "The site's domain, e.g. movies.example.com (no https://)"
ask GOOGLE_CLIENT_ID String "Google OAuth client ID"
ask TMDB_API_KEY SecureString "TMDB API key (v3)"
ask OMDB_API_KEY SecureString "OMDB API key"
ask AWS_BEARER_TOKEN_BEDROCK SecureString "Bedrock API key (empty in the live account: it uses a role)"
ask LANGFUSE_PUBLIC_KEY String "Langfuse public key, pk-lf-... (empty to skip: no tracing)"
ask LANGFUSE_SECRET_KEY SecureString "Langfuse secret key, sk-lf-... (empty to skip: no tracing)"
ask LANGFUSE_HOST String "Langfuse host, e.g. https://cloud.langfuse.com or https://us.cloud.langfuse.com"
echo "Done. The instance reads these at its next boot or deploy."
