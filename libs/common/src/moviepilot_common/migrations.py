from alembic import context
from sqlalchemy import MetaData

from .database import make_engine
from .settings import Settings


def run_migrations(metadata: MetaData) -> None:
    """Called by each service's migrations/env.py.

    No schema is named: each role's search_path starts with its own schema, so tables and
    Alembic's version table land there. Naming it as well makes autogenerate drop the latter.
    """
    engine = make_engine(Settings().database_url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
