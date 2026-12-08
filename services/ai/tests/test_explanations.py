"""GET /explanations/{user}/{tmdb_id}: "Why you'll like it"."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session

from ai.models import Explanation
from ai.prompt import PROMPT_FIELDS, PROMPT_VERSION

# The same as in conftest.py, which tests cannot import.
DANA, LEE = 1, 2
EX_MACHINA, ARRIVAL, HER, MOON, SAW = 264660, 329865, 152601, 17431, 176

PATH = f"/explanations/{DANA}/{EX_MACHINA}"


def assert_problem(response, status, code):
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"] == f"urn:moviepilot:problem:{code}"


def test_an_explanation_is_grounded_in_the_movie_and_the_nearest_rated_movies(
    as_user, explainer, recommender
):
    response = as_user(DANA).get(PATH)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["tmdb_id"] == EX_MACHINA
    assert body["text"].startswith("You gave Arrival 5 stars")
    assert body["based_on"] == [ARRIVAL, HER, MOON]
    assert body["cached"] is False

    [(system, user)] = explainer.prompts
    assert "two sentences" in system
    for fact in [
        "Ex Machina",
        "2015",
        "Alex Garland",
        "Alicia Vikander",
        "Science Fiction",
        "test whether a robot can truly think",
    ]:
        assert fact in user
    for rated in ["Arrival (2016): 5 stars", "Her (2013): 5 stars", "Moon (2009): 4 stars."]:
        assert rated in user
    # The recommender is asked with the user's own session, not a shared secret.
    assert recommender.cookies[0].startswith("session=")


def test_a_disliked_neighbour_is_given_as_one(as_user, explainer, recommender):
    recommender.neighbours.append({"tmdb_id": SAW, "stars": 1, "similarity": 0.6})
    as_user(DANA).get(PATH)
    [(_, user)] = explainer.prompts
    assert "Saw (2004): 1 star." in user


def test_a_second_request_is_served_from_the_cache(as_user, explainer):
    dana = as_user(DANA)
    first = dana.get(PATH).json()
    second = dana.get(PATH).json()
    assert second["text"] == first["text"]
    assert second["cached"] is True
    assert len(explainer.prompts) == 1


def test_a_new_rating_that_changes_the_grounding_makes_a_new_explanation(
    as_user, explainer, recommender
):
    dana = as_user(DANA)
    first = dana.get(PATH).json()
    recommender.neighbours[2]["stars"] = 5  # Dana changed Moon from 4 to 5 stars.
    second = dana.get(PATH).json()
    assert second["cached"] is False
    assert second["text"] != first["text"]
    assert len(explainer.prompts) == 2


def test_a_similarity_change_alone_keeps_the_cached_one(as_user, explainer, recommender):
    dana = as_user(DANA)
    dana.get(PATH)
    recommender.neighbours[0]["similarity"] = 0.6
    assert dana.get(PATH).json()["cached"] is True
    assert len(explainer.prompts) == 1


def test_each_user_has_their_own(as_user, explainer):
    as_user(DANA).get(PATH)
    as_user(LEE).get(f"/explanations/{LEE}/{EX_MACHINA}")
    assert len(explainer.prompts) == 2


def test_bedrock_down_is_a_problem_and_nothing_is_cached(as_user, explainer):
    explainer.down = True
    dana = as_user(DANA)
    assert_problem(dana.get(PATH), 503, "explanation_unavailable")
    explainer.down = False
    assert dana.get(PATH).json()["cached"] is False


def test_new_explanations_are_limited_per_hour_but_cached_ones_are_not(as_user, recommender, app):
    dana = as_user(DANA)
    for stars in (5, 4, 3):  # The test app allows 3 an hour.
        recommender.neighbours[0]["stars"] = stars
        assert dana.get(PATH).status_code == 200
    recommender.neighbours[0]["stars"] = 2
    assert_problem(dana.get(PATH), 429, "too_many_explanations")
    recommender.neighbours[0]["stars"] = 5
    assert dana.get(PATH).json()["cached"] is True

    # An hour later, new ones may be made again.
    with Session(app.state.engine) as session:
        session.execute(
            update(Explanation).values(created_at=datetime.now(UTC) - timedelta(hours=2))
        )
        session.commit()
    recommender.neighbours[0]["stars"] = 2
    assert dana.get(PATH).status_code == 200


@pytest.mark.parametrize(
    ("status", "code"), [(409, "need_more_ratings"), (503, "profile_not_ready")]
)
def test_the_recommenders_problems_are_passed_on(as_user, recommender, explainer, status, code):
    recommender.problem = (status, code)
    response = as_user(DANA).get(PATH)
    assert_problem(response, status, code)
    if status == 409:
        assert "3 more" in response.json()["detail"]
    assert explainer.prompts == []


def test_a_movie_without_an_embedding_is_not_found(as_user, recommender):
    recommender.problem = (404, "movie_not_found")
    assert_problem(as_user(DANA).get(PATH), 404, "movie_not_found")


def test_a_movie_not_in_the_catalog_is_not_found(as_user):
    assert_problem(as_user(DANA).get(f"/explanations/{DANA}/12345"), 404, "movie_not_found")


def test_with_no_rated_neighbour_there_is_nothing_to_explain(as_user, recommender, explainer):
    recommender.neighbours = []
    assert_problem(as_user(DANA).get(PATH), 503, "explanation_unavailable")
    assert explainer.prompts == []


@pytest.mark.parametrize("down", ["recommender", "catalog"])
def test_a_service_down_is_a_problem(as_user, recommender, catalog, down):
    {"recommender": recommender, "catalog": catalog}[down].down = True
    assert_problem(as_user(DANA).get(PATH), 503, f"{down}_unavailable")


def test_only_the_signed_in_user_may_ask(app, as_user):
    assert_problem(TestClient(app).get(PATH), 401, "not_signed_in")
    assert_problem(as_user(LEE).get(PATH), 403, "not_your_profile")


def test_every_explanation_is_traced(as_user, tracer):
    dana = as_user(DANA)
    dana.get(PATH)
    [trace] = tracer.named("why-youll-like-it")
    assert trace["user_id"] == DANA
    assert trace["input"] == {"tmdb_id": EX_MACHINA, "title": "Ex Machina"}
    assert trace["output"].startswith("You gave Arrival")
    assert trace["metadata"]["cached"] is False
    assert trace["metadata"]["based_on"] == [ARRIVAL, HER, MOON]
    assert trace["metadata"]["model"] == "fake-claude"
    assert trace["metadata"]["prompt_version"] == PROMPT_VERSION

    [similar] = tracer.named("retrieve-similar-rated-movies")
    assert similar["type"] == "retriever"
    assert [n["tmdb_id"] for n in similar["output"]] == [ARRIVAL, HER, MOON]
    [details] = tracer.named("fetch-movie-details")
    assert details["type"] == "retriever"
    # Only what goes into the prompt, so the trace shows exactly what Claude was given.
    assert set(details["output"]["movie"]) == set(PROMPT_FIELDS)
    assert details["output"]["rated"][0] == {"title": "Arrival", "year": 2016}
    assert [m["title"] for m in details["output"]["rated"]] == ["Arrival", "Her", "Moon"]
    # The Claude call itself is traced by the Anthropic SDK (see llm.py), not here.
    assert {o["type"] for o in tracer.observations} == {"trace", "retriever"}

    dana.get(PATH)  # Cached: traced as such, still with what it is based on.
    cached = tracer.named("why-youll-like-it")[1]
    assert cached["metadata"]["cached"] is True
    assert cached["metadata"]["based_on"] == [ARRIVAL, HER, MOON]


def test_a_failed_call_is_traced_as_an_error(as_user, explainer, tracer):
    explainer.down = True
    as_user(DANA).get(PATH)
    [trace] = tracer.named("why-youll-like-it")
    assert trace["level"] == "ERROR"
    assert "ThrottlingException" in trace["status_message"]
