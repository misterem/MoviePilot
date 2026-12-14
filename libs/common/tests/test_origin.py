"""Requests through CloudFront must carry our distribution's secret header (ORIGIN_SECRET)."""

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from moviepilot_common import create_base_app, make_engine

DEAD_DATABASE = "postgresql+psycopg://nobody:nothing@127.0.0.1:1/none"
SECRET = "s3cret-value"
CLOUDFRONT = {"X-Amz-Cf-Id": "abc123=="}


def make_client(monkeypatch, secret: str | None) -> TestClient:
    if secret is None:
        monkeypatch.delenv("ORIGIN_SECRET", raising=False)
    else:
        monkeypatch.setenv("ORIGIN_SECRET", secret)
    router = APIRouter()

    @router.get("/movies")
    def movies():
        return []

    app = create_base_app("test", make_engine(DEAD_DATABASE), routers=[router])
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def client(monkeypatch):
    return make_client(monkeypatch, SECRET)


def test_cloudfront_request_with_the_secret_passes(client):
    response = client.get("/movies", headers=CLOUDFRONT | {"X-Origin-Verify": SECRET})
    assert response.status_code == 200


def test_cloudfront_request_without_the_secret_is_refused(client):
    # Another CloudFront distribution pointed at our instance: it cannot know the secret.
    response = client.get("/movies", headers=CLOUDFRONT)
    assert response.status_code == 403
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"] == "urn:moviepilot:problem:forbidden_origin"


def test_cloudfront_request_with_a_wrong_secret_is_refused(client):
    response = client.get("/movies", headers=CLOUDFRONT | {"X-Origin-Verify": "guess"})
    assert response.status_code == 403


def test_calls_between_services_need_no_secret(client):
    # On the Docker network: no CloudFront header, e.g. users-ratings → recommender, health checks.
    assert client.get("/movies").status_code == 200


def test_without_a_configured_secret_nothing_is_checked(monkeypatch):
    # Locally and in tests ORIGIN_SECRET is not set.
    client = make_client(monkeypatch, None)
    assert client.get("/movies", headers=CLOUDFRONT).status_code == 200


def test_an_empty_secret_counts_as_not_configured(monkeypatch):
    client = make_client(monkeypatch, "")
    assert client.get("/movies", headers=CLOUDFRONT).status_code == 200
