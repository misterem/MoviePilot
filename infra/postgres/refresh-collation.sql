-- After the Postgres image moves to a newer glibc (a new Debian release), text sort order may
-- change. Postgres then warns "collation version mismatch" and CREATE DATABASE (restore.sh --check)
-- fails. This checks the indexes, rebuilds them with the new sort order and records the new
-- version. Back up first. Run as postgres, for example:
--   docker compose exec -T postgres psql -U postgres -X -f - < infra/postgres/refresh-collation.sql
\set ON_ERROR_STOP on

\c moviepilot
-- Fails (and stops here) if an index is out of order or misses a row.
CREATE EXTENSION IF NOT EXISTS amcheck;
SELECT c.oid::regclass AS index_checked, bt_index_check(c.oid, true)
FROM pg_index i
JOIN pg_class c ON c.oid = i.indexrelid
JOIN pg_am am ON am.oid = c.relam
WHERE am.amname = 'btree' AND i.indisvalid
  AND c.relnamespace::regnamespace::text IN ('users_ratings', 'catalog', 'recommender', 'ai');
DROP EXTENSION amcheck;
REINDEX DATABASE moviepilot;
ALTER DATABASE moviepilot REFRESH COLLATION VERSION;

-- No tables of ours, but template1 is copied by CREATE DATABASE and must match too.
\c postgres
REINDEX DATABASE postgres;
ALTER DATABASE postgres REFRESH COLLATION VERSION;
\c template1
REINDEX DATABASE template1;
ALTER DATABASE template1 REFRESH COLLATION VERSION;

SELECT datname, datcollversion, pg_database_collation_actual_version(oid) AS actual
FROM pg_database WHERE datallowconn ORDER BY 1;
