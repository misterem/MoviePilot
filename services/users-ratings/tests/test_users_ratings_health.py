from fastapi.testclient import TestClient

from users_ratings.main import create_app


def test_health_is_ok_with_a_migrated_database(service_database, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", service_database("users-ratings"))
    response = TestClient(create_app()).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_is_a_problem_when_the_database_is_down(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://nobody:nothing@127.0.0.1:1/none")
    response = TestClient(create_app()).get("/health")
    assert response.status_code == 503
    assert response.json()["type"] == "urn:moviepilot:problem:database_unavailable"
