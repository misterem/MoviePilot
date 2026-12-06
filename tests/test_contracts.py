import pytest
import schemathesis

from export_contracts import SERVICES, contract_path, load_app, render_contract
from users_ratings.google import InvalidGoogleToken


@pytest.mark.parametrize("service", SERVICES)
def test_committed_contract_is_up_to_date(service, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://unused")
    assert contract_path(service).read_text() == render_contract(service), (
        "Run `uv run scripts/export_contracts.py` and commit the result"
    )


class RefuseEveryToken:
    """Tests never reach Google: every token is refused, as a forged one would be."""

    def verify(self, credential):
        raise InvalidGoogleToken("refused in tests")


@pytest.fixture(params=SERVICES)
def api(request, service_database, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", service_database(request.param))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client.apps.googleusercontent.com")
    app = load_app(request.param)
    if request.param == "users-ratings":
        app.state.google = RefuseEveryToken()
    return schemathesis.openapi.from_asgi("/openapi.json", app)


schema = schemathesis.pytest.from_fixture("api")


@schema.parametrize()
def test_responses_match_the_contract(case):
    case.call_and_validate()
