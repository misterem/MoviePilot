from sqlalchemy import Engine, create_engine


def make_engine(database_url: str) -> Engine:
    # pre_ping replaces pooled connections that died, e.g. after Postgres restarts.
    return create_engine(
        database_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 2},
    )
