#!/bin/sh
# Writes a migration from a service's model changes. Review the file before committing it.
# Usage: scripts/new_migration.sh <service> "<message>"
set -eu
service=$1
message=$2
cd "$(dirname "$0")/.."

# Runs inside the service's image, which can reach Postgres. Only its files are written here.
docker compose run --rm --build --user "$(id -u):$(id -g)" \
  -v "$PWD/services/$service/migrations:/app/migrations" "$service" \
  sh -c 'alembic upgrade head && exec alembic revision --autogenerate -m "$1"' sh "$message"

uv run ruff format "services/$service/migrations"
uv run ruff check --fix "services/$service/migrations"
