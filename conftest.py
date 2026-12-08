"""Fixtures shared by all tests: one real Postgres, set up the same way as in compose."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from testcontainers.community.postgres import PostgresContainer

ROOT = Path(__file__).parent
PASSWORD = "test"


@pytest.fixture(scope="session")
def postgres():
    container = (
        PostgresContainer(
            "pgvector/pgvector:1.0.0-pg18-trixie", dbname="moviepilot", password=PASSWORD
        )
        .with_volume_mapping(
            str(ROOT / "infra/postgres/init.sh"), "/docker-entrypoint-initdb.d/init.sh", "ro"
        )
        .with_env("USERS_RATINGS_DB_PASSWORD", PASSWORD)
        .with_env("CATALOG_DB_PASSWORD", PASSWORD)
        .with_env("RECOMMENDER_DB_PASSWORD", PASSWORD)
        .with_env("AI_DB_PASSWORD", PASSWORD)
    )
    with container:
        yield container


@pytest.fixture(autouse=True)
def enricher_secret(monkeypatch):
    """Catalog does not start without it."""
    monkeypatch.setenv("ENRICHER_SECRET", "test-secret")
    return "test-secret"


@pytest.fixture(autouse=True)
def users_ratings_secrets(monkeypatch):
    """users-ratings does not start without them."""
    monkeypatch.setenv("JWT_SECRET", "test-jwt-secret-that-is-at-least-32-bytes")
    monkeypatch.setenv("INTERNAL_SECRET", "test-internal-secret")


@pytest.fixture
def service_database(postgres, monkeypatch):
    """Returns a function: service name -> URL of its migrated database, as its own role."""

    def get(service: str) -> str:
        role = service.replace("-", "_")
        host, port = postgres.get_container_host_ip(), postgres.get_exposed_port(5432)
        url = f"postgresql+psycopg://{role}:{PASSWORD}@{host}:{port}/moviepilot"
        monkeypatch.setenv("DATABASE_URL", url)
        command.upgrade(Config(ROOT / "services" / service / "alembic.ini"), "head")
        return url

    return get
