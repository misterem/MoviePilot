from sqlalchemy import MetaData

from moviepilot_common.migrations import run_migrations

# Replace with the service's own metadata when it gets its first table.
run_migrations(MetaData())
