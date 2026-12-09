"""The fake Claude of the end-to-end test stack, run through the real agent and explanations."""

import pytest
from pydantic import ValidationError

from ai.e2e import E2eChat, E2eExplainer
from ai.llm import BedrockChat, BedrockExplainer
from ai.main import AiSettings, create_app

# The same as in conftest.py, which tests cannot import.
DANA = 1
EX_MACHINA = 264660
GALAXY_QUEST, PALM_SPRINGS, SAFETY = 926, 587792, 84332


def test_the_fake_agent_answers_with_the_first_three_recommendations(app, as_user):
    app.state.chat = E2eChat()
    response = as_user(DANA).post("/agent/ask", json={"request": "something fun"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"] == "something fun"
    assert [p["tmdb_id"] for p in body["picks"]] == [GALAXY_QUEST, PALM_SPRINGS, SAFETY]


def test_the_fake_explainer_gives_two_points(app, as_user):
    app.state.explainer = E2eExplainer()
    response = as_user(DANA).get(f"/explanations/{DANA}/{EX_MACHINA}")
    assert response.status_code == 200, response.text
    assert len(response.json()["text"].splitlines()) == 2


def test_fakes_are_off_unless_asked(service_database, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", service_database("ai"))
    real = create_app()
    assert isinstance(real.state.chat, BedrockChat)
    assert isinstance(real.state.explainer, BedrockExplainer)
    monkeypatch.setenv("E2E_FAKES", "true")
    fake = create_app()
    assert isinstance(fake.state.chat, E2eChat)
    assert isinstance(fake.state.explainer, E2eExplainer)
    for made in (real, fake):
        made.state.engine.dispose()


def test_fakes_refuse_to_start_in_production(service_database, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", service_database("ai"))
    monkeypatch.setenv("E2E_FAKES", "true")
    monkeypatch.setenv("LANGFUSE_ENVIRONMENT", "production")
    with pytest.raises(ValidationError, match="only for the test stack"):
        AiSettings()
