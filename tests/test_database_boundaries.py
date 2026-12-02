import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from export_contracts import SERVICES
from moviepilot_common import make_engine

SCHEMAS = [service.replace("-", "_") for service in SERVICES]


@pytest.mark.parametrize("service", SERVICES)
def test_migrations_are_tracked_in_the_services_own_schema(service, service_database):
    engine = make_engine(service_database(service))
    with engine.connect() as connection:
        found = connection.scalars(
            text("SELECT schemaname FROM pg_tables WHERE tablename = 'alembic_version'")
        ).all()
    engine.dispose()
    assert service.replace("-", "_") in found
    assert "public" not in found


@pytest.mark.parametrize("service", SERVICES)
def test_a_service_cannot_read_another_schema(service, service_database):
    for other in SERVICES:
        service_database(other)
    engine = make_engine(service_database(service))
    for schema in SCHEMAS:
        query = text(f"SELECT * FROM {schema}.alembic_version")
        with engine.connect() as connection:
            if schema == service.replace("-", "_"):
                connection.execute(query)
            else:
                with pytest.raises(ProgrammingError, match="permission denied"):
                    connection.execute(query)
    engine.dispose()


@pytest.mark.parametrize("service", SERVICES)
def test_pgvector_is_available(service, service_database):
    engine = make_engine(service_database(service))
    with engine.connect() as connection:
        distance = connection.scalar(text("SELECT '[1,0]'::vector <=> '[1,0]'::vector"))
    engine.dispose()
    assert distance == 0
