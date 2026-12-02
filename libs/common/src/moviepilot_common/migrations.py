from alembic import context
from sqlalchemy import MetaData

from .database import make_engine
from .settings import Settings


def run_migrations(schema: str, metadata: MetaData | None = None) -> None:
    """Called by each service's migrations/env.py. The version table lives in `schema`."""
    engine = make_engine(Settings().database_url)
    with engine.connect() as connection:
        context.configure(
            connection=connection, target_metadata=metadata, version_table_schema=schema
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
