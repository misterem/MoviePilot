#!/bin/bash
# Runs once, when the Postgres volume is empty: one role and one schema per service.
# A role owns only its own schema, so a service cannot read another service's tables.
set -euo pipefail

create_service() {
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v name="$1" -v password="$2" <<'SQL'
CREATE ROLE :"name" LOGIN PASSWORD :'password';
CREATE SCHEMA :"name" AUTHORIZATION :"name";
ALTER ROLE :"name" SET search_path = :"name", public;
SQL
}

psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c 'CREATE EXTENSION vector'
create_service users_ratings "$USERS_RATINGS_DB_PASSWORD"
create_service catalog "$CATALOG_DB_PASSWORD"
create_service recommender "$RECOMMENDER_DB_PASSWORD"
create_service ai "$AI_DB_PASSWORD"
