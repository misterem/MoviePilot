import pytest
from alembic import command
from alembic.config import Config

from export_contracts import SERVICES


@pytest.mark.parametrize("service", SERVICES)
def test_autogenerate_finds_no_changes_on_a_migrated_database(service, service_database, request):
    """Fails if a model has no migration, or if autogenerate wants to drop alembic_version."""
    service_database(service)
    command.check(Config(request.config.rootpath / "services" / service / "alembic.ini"))
