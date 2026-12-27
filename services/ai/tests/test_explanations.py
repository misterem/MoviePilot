"""GET /explanations/{user}/{tmdb_id}: "Why you'll like it"."""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session

from ai.models import ExplanationUsage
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


def test_each_point_of_the_answer_is_a_line_of_the_text(as_user, explainer):
    explainer.answer = "<point>You gave Arrival 5 stars.</point>\n<point>It is quiet too.</point>"
    dana = as_user(DANA)
    lines = "You gave Arrival 5 stars.\nIt is quiet too."
    assert dana.get(PATH).json()["text"] == lines
    assert dana.get(PATH).json() == {  # Stored that way too.
        "tmdb_id": EX_MACHINA,
        "text": lines,
        "based_on": [ARRIVAL, HER, MOON],
        "cached": True,
    }


def test_an_answer_with_no_text_is_not_stored(as_user, explainer):
    explainer.answer = "<point></point>"
    dana = as_user(DANA)
    assert_problem(dana.get(PATH), 503, "explanation_unavailable")
    explainer.answer = None
    assert dana.get(PATH).json()["cached"] is False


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
    assert as_user(LEE).get(f"/explanations/{LEE}/{EX_MACHINA}").status_code == 200

    # The next hour, new ones may be made again.
    with Session(app.state.engine) as session:
        session.execute(
            update(ExplanationUsage).values(hour=ExplanationUsage.hour - timedelta(hours=1))
        )
        session.commit()
    recommender.neighbours[0]["stars"] = 2
    assert dana.get(PATH).status_code == 200


def test_failed_calls_count_towards_the_limit(as_user, explainer):
    dana = as_user(DANA)
    explainer.down = True
    for _ in range(3):
        assert_problem(dana.get(PATH), 503, "explanation_unavailable")
    explainer.down = False
    assert_problem(dana.get(PATH), 429, "too_many_explanations")


def test_all_users_together_are_limited_per_day_but_cached_ones_are_not(as_user, explainer, app):
    app.state.settings.explanations_per_day = 4
    dana, lee = as_user(DANA), as_user(LEE)
    for movie in (EX_MACHINA, ARRIVAL, HER):
        assert dana.get(f"/explanations/{DANA}/{movie}").status_code == 200
    assert lee.get(f"/explanations/{LEE}/{EX_MACHINA}").status_code == 200
    calls = len(explainer.prompts)
    # Lee has made only one, but the site its 4 of the day.
    assert_problem(lee.get(f"/explanations/{LEE}/{ARRIVAL}"), 429, "daily_limit_reached")
    assert len(explainer.prompts) == calls
    assert lee.get(f"/explanations/{LEE}/{EX_MACHINA}").json()["cached"] is True


def test_requests_at_the_same_time_cannot_get_past_the_limit(as_user, explainer):
    explainer.delay = 0.5
    paths = [f"/explanations/{DANA}/{movie}" for movie in (EX_MACHINA, ARRIVAL, HER, MOON, SAW)]
    start = time.monotonic()
    with ThreadPoolExecutor(len(paths)) as pool:
        statuses = sorted(pool.map(lambda path: as_user(DANA).get(path).status_code, paths))
    assert time.monotonic() - start < 1.2  # They did wait for Claude at the same time.
    assert statuses == [200, 200, 200, 429, 429]
    assert len(explainer.prompts) == 3


def test_no_database_connection_is_held_while_claude_writes(as_user, app, explainer):
    held = []
    explainer.during = lambda: held.append(app.state.engine.pool.checkedout())
    assert as_user(DANA).get(PATH).status_code == 200
    assert held == [0]


def test_the_movies_are_fetched_from_catalog_at_the_same_time(as_user, catalog):
    catalog.delay = 0.3  # The movie and its three rated neighbours: 1.2 s one by one.
    start = time.monotonic()
    assert as_user(DANA).get(PATH).status_code == 200
    assert time.monotonic() - start < 0.9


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
