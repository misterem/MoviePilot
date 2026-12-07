from sqlalchemy import Engine, create_engine

# TCP keepalives notice a database host that went away (network cut, instance stopped) within
# about a minute, instead of a request waiting on a dead connection until the OS gives up.
CONNECT_ARGS = {
    "connect_timeout": 2,
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
    "tcp_user_timeout": 30_000,
}


def make_engine(database_url: str) -> Engine:
    # pre_ping replaces pooled connections that died, e.g. after Postgres restarts.
    return create_engine(database_url, pool_pre_ping=True, connect_args=CONNECT_ARGS)
