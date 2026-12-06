import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from moviepilot_common import ProblemError, create_base_app, make_engine

DEAD_DATABASE = "postgresql+psycopg://nobody:nothing@127.0.0.1:1/none"


@pytest.fixture
def client():
    router = APIRouter()

    @router.get("/boom")
    def boom():
        raise RuntimeError("secret detail")

    @router.get("/conflict")
    def conflict():
        raise ProblemError(409, "need_more_ratings", "Rate more movies", "3 of 10 ratings")

    @router.get("/items/{item_id}")
    def item(item_id: int):
        return {"id": item_id}

    @router.put("/things/{thing_id}")
    def put_thing(thing_id: int):
        return {}

    @router.delete("/things/{thing_id}")
    def delete_thing(thing_id: int):
        return {}

    app = create_base_app("test", make_engine(DEAD_DATABASE), routers=[router])
    return TestClient(app, raise_server_exceptions=False)


def assert_problem(response, status, code):
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["type"] == f"urn:moviepilot:problem:{code}"
    assert body["status"] == status
    assert body["title"]
    return body


def test_problem_error_becomes_a_problem_response(client):
    body = assert_problem(client.get("/conflict"), 409, "need_more_ratings")
    assert body["title"] == "Rate more movies"
    assert body["detail"] == "3 of 10 ratings"


def test_unknown_path_is_a_problem(client):
    assert_problem(client.get("/nope"), 404, "not_found")


def test_wrong_method_is_a_problem_and_keeps_the_allow_header(client):
    response = client.delete("/conflict")
    assert_problem(response, 405, "method_not_allowed")
    assert response.headers["allow"] == "GET"


def test_allow_lists_the_methods_of_every_route_on_the_path(client):
    response = client.post("/things/1")
    assert_problem(response, 405, "method_not_allowed")
    assert response.headers["allow"] == "DELETE, PUT"


def test_allow_falls_back_to_starlette_when_the_search_finds_nothing():
    """The search does not handle routers included with a prefix; then Starlette's header stays."""
    router = APIRouter()

    @router.put("/things/{thing_id}")
    def put_thing(thing_id: int):
        return {}

    app = create_base_app("test", make_engine(DEAD_DATABASE))
    app.include_router(router, prefix="/v1")
    response = TestClient(app).post("/v1/things/1")
    assert_problem(response, 405, "method_not_allowed")
    assert response.headers["allow"] == "PUT"


def test_invalid_input_names_the_field_without_echoing_the_value(client):
    response = client.get("/items/not-a-number")
    body = assert_problem(response, 422, "validation_error")
    assert body["errors"][0]["field"] == "path.item_id"
    assert "not-a-number" not in response.text


def test_unexpected_error_hides_its_message(client):
    response = client.get("/boom")
    assert_problem(response, 500, "internal_error")
    assert "secret detail" not in response.text


def test_health_is_a_503_problem_when_the_database_is_down(client):
    assert_problem(client.get("/health"), 503, "database_unavailable")


def test_openapi_documents_every_error_as_a_problem(client):
    schema = client.get("/openapi.json").json()
    for path in schema["paths"].values():
        for operation in path.values():
            content = operation["responses"]["default"]["content"]
            assert content == {
                "application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}
            }
            assert "422" not in operation["responses"]
    assert "Problem" in schema["components"]["schemas"]
