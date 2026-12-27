"""POST /agent/ask: "What should I watch?". Claude is a scripted fake, so each test fixes what the
model asks for and checks what the tools did with it: which services were called, with which
filters, and what the model was given back."""

import json
import time
from datetime import timedelta
from itertools import count

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session

from ai import agent_graph
from ai.llm import ChatTimeout, ChatUnavailable
from ai.models import DailyUsage

# The same as in conftest.py, which tests cannot import.
DANA, LEE = 1, 2
ARRIVAL, HER, MOON, SAW = 329865, 152601, 17431, 176
GALAXY_QUEST, PALM_SPRINGS, SAFETY, INTERSTELLAR = 926, 587792, 84332, 157336

ARRIVAL_LIGHTER = "Something like Arrival but lighter, under 2 h"
_ids = count(1)


def tool_use(name: str, **input) -> dict:
    return {"type": "tool_use", "id": f"toolu_{next(_ids)}", "name": name, "input": input}


def constraints(summary: str, **fields) -> list[dict]:
    return [tool_use("set_constraints", summary=summary, **fields)]


def answer(*picks: tuple[int, str]) -> list[dict]:
    return [tool_use("answer", picks=[{"tmdb_id": m, "reason": r} for m, r in picks])]


def tool_results(call: dict) -> dict[str, dict]:
    """The tool results the model was given in this call, by tool name."""
    *_, asked, answered = call["messages"]
    names = {b["id"]: b["name"] for b in asked["content"] if b["type"] == "tool_use"}
    results: dict[str, dict] = {}
    for block in answered["content"]:
        results.setdefault(names[block["tool_use_id"]], []).append(
            {"content": json.loads(block["content"]), "is_error": block.get("is_error", False)}
        )
    return results


def assert_problem(response, status, code):
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"] == f"urn:moviepilot:problem:{code}"


def ask(client: TestClient, request: str = ARRIVAL_LIGHTER, **fields):
    return client.post("/agent/ask", json={"request": request} | fields)


def script_arrival_lighter(chat):
    chat.script = [
        constraints(
            "similar to Arrival, lighter in tone, shorter than 2 hours",
            like_titles=["Arrival"],
            max_runtime=120,
            exclude_genres=["Horror", "War"],
            mood="lighter",
        ),
        [tool_use("search_movies", query="Arrival"), tool_use("get_taste_profile")],
        [
            tool_use(
                "get_recommendations",
                like=[ARRIVAL],
                max_runtime=120,
                exclude_genres=["Horror", "War"],
            )
        ],
        answer(
            (GALAXY_QUEST, "First contact played for laughs. You gave Arrival 5 stars."),
            (SAFETY, "Time travel at human scale, warm and funny."),
            (PALM_SPRINGS, "Plays with time in a light romance."),
        ),
    ]


def test_like_arrival_but_lighter_under_two_hours(as_user, chat, catalog, recommender, tracer):
    script_arrival_lighter(chat)
    response = ask(as_user(DANA))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"] == "similar to Arrival, lighter in tone, shorter than 2 hours"
    assert [p["title"] for p in body["picks"]] == [
        "Galaxy Quest",
        "Safety Not Guaranteed",
        "Palm Springs",
    ]
    assert body["picks"][0] == {
        "tmdb_id": GALAXY_QUEST,
        "title": "Galaxy Quest",
        "year": 1999,
        "runtime": 102,
        "poster_path": None,
        "match_pct": 91,
        "reason": "First contact played for laughs. You gave Arrival 5 stars.",
    }
    assert body["method"] == "predicted"

    # The request is parsed first, with the constraints tool forced.
    parse = chat.calls[0]
    assert parse["tool_choice"] == {"type": "tool", "name": "set_constraints"}
    assert parse["messages"][0]["content"].endswith(ARRIVAL_LIGHTER + "\n</request>")
    # Then the agent may use every tool, and must use one each turn.
    agent = chat.calls[1]
    assert agent["tools"] == ["search_movies", "get_taste_profile", "get_recommendations", "answer"]
    assert agent["tool_choice"] == {"type": "any"}
    assert '"max_runtime": 120' in agent["system"]

    # search_movies found Arrival; the taste profile has the user's best and worst.
    results = tool_results(chat.calls[2])
    [search] = results["search_movies"]
    assert search["content"]["movies"][0] == {"tmdb_id": ARRIVAL, "title": "Arrival", "year": 2016}
    [profile] = results["get_taste_profile"]
    assert profile["content"]["rating_count"] == 10
    assert {"title": "Her", "year": 2013, "stars": 5} in profile["content"]["liked"]
    assert profile["content"]["disliked"] == [{"title": "Saw", "year": 2004, "stars": 1}]

    # get_recommendations: catalog filters, then the recommender ranks what passed.
    assert catalog.filters == [{"max_runtime": ["120"], "exclude_genres": ["Horror", "War"]}]
    [rank] = recommender.ranks
    assert rank["body"]["like"] == [ARRIVAL]
    assert rank["body"]["based_on"] == 3
    assert GALAXY_QUEST in rank["body"]["ids"]
    [recommended] = tool_results(chat.calls[3])["get_recommendations"]
    galaxy_quest = recommended["content"]["movies"][0]
    assert galaxy_quest["title"] == "Galaxy Quest"
    assert galaxy_quest["match_pct"] == 91
    assert galaxy_quest["runtime"] == 102
    assert "mistaken for real heroes" in galaxy_quest["overview"]
    # With each movie, the user's rated movies most like it: what its reason can cite.
    assert galaxy_quest["based_on"] == [
        {"title": "Arrival", "year": 2016, "stars": 5},
        {"title": "Her", "year": 2013, "stars": 5},
        {"title": "Moon", "year": 2009, "stars": 4},
    ]
    # The recommender is asked with the user's own session.
    assert all(cookie.startswith("session=") for cookie in recommender.cookies)

    # One trace, with each tool call in it.
    [trace] = tracer.named("what-should-i-watch")
    assert trace["as_type"] == "agent"
    assert trace["input"] == {"request": ARRIVAL_LIGHTER}
    assert [p["title"] for p in trace["output"]["picks"]][0] == "Galaxy Quest"
    tools = [o["name"] for o in tracer.observations if o["type"] == "tool"]
    # Each tool call is inside the trace, though it ran in its own thread.
    assert {o["parent"] for o in tracer.observations if o["type"] == "tool"} == {
        "what-should-i-watch"
    }
    assert tools == ["search_movies", "get_taste_profile", "get_recommendations"]
    [parsed] = tracer.named("parse-request")
    assert parsed["output"]["max_runtime"] == 120


def test_a_90s_comedy_filters_by_genre_and_years_without_a_search(
    as_user, chat, catalog, recommender
):
    chat.script = [
        constraints("a comedy from the 1990s", genres=["Comedy"], min_year=1990, max_year=1999),
        [tool_use("get_recommendations", genres=["Comedy"], min_year=1990, max_year=1999)],
        answer((GALAXY_QUEST, "A 1999 comedy.")),
    ]
    catalog.filtered = [GALAXY_QUEST]
    body = ask(as_user(DANA), "a 90s comedy").json()
    assert [p["tmdb_id"] for p in body["picks"]] == [GALAXY_QUEST]
    assert catalog.filters == [{"genres": ["Comedy"], "min_year": ["1990"], "max_year": ["1999"]}]
    assert recommender.ranks[0]["body"] == {
        "ids": [GALAXY_QUEST],
        "like": [],
        "limit": 10,
        "based_on": 3,
    }


def test_the_match_method_the_user_picked_is_used(as_user, chat, recommender):
    chat.script = [
        constraints("anything but horror", exclude_genres=["Horror"]),
        [tool_use("get_recommendations", exclude_genres=["Horror"], limit=3)],
        answer((PALM_SPRINGS, "A light comedy.")),
    ]
    ask(as_user(DANA), "anything but horror", method="similarity")
    assert recommender.ranks[0]["query"] == {"method": "similarity"}
    assert recommender.ranks[0]["body"]["limit"] == 3


def test_only_picks_the_tools_returned_are_kept_at_most_five_and_once(as_user, chat):
    chat.script = [
        constraints("something good"),
        [tool_use("get_recommendations")],
        answer(
            (GALAXY_QUEST, "Good."),
            (INTERSTELLAR, "Never recommended: made up by the model."),
            (GALAXY_QUEST, "Twice."),
            (SAFETY, "  "),
            (PALM_SPRINGS, "Good too."),
        ),
    ]
    body = ask(as_user(DANA), "something good").json()
    assert [p["tmdb_id"] for p in body["picks"]] == [GALAXY_QUEST, PALM_SPRINGS]


def test_no_movie_passes_the_filters(as_user, chat, catalog, recommender):
    catalog.filtered = [INTERSTELLAR]
    recommender.ranked = []
    chat.script = [
        constraints("a silent movie under an hour", max_runtime=60),
        [tool_use("get_recommendations", max_runtime=60)],
        answer(),
    ]
    body = ask(as_user(DANA), "a silent movie under an hour").json()
    assert body["picks"] == []
    [recommended] = tool_results(chat.calls[2])["get_recommendations"]
    assert recommended["content"]["movies"] == []


def test_when_the_tools_services_fail_it_is_no_answer_not_nothing_fits(
    as_user, chat, recommender, tracer
):
    recommender.down = True
    chat.script = [
        constraints("something good"),
        [tool_use("get_recommendations"), tool_use("search_movies", query="Arrival")],
        answer(),
    ]
    assert_problem(ask(as_user(DANA), "something good"), 503, "agent_unavailable")
    # The model was told, and could have gone on without them.
    results = tool_results(chat.calls[2])
    assert results["get_recommendations"][0]["is_error"] is True
    assert "recommender" in results["get_recommendations"][0]["content"]["error"]
    [trace] = tracer.named("what-should-i-watch")
    assert trace["level"] == "ERROR"


def test_without_an_answer_in_time_the_best_matches_found_are_given(as_user, chat, tracer):
    chat.script = [
        constraints("something good"),
        [tool_use("get_recommendations")],
        ChatTimeout("APITimeoutError"),
    ]
    response = ask(as_user(DANA), "something good")
    assert response.status_code == 200, response.text
    picks = response.json()["picks"]
    assert [p["tmdb_id"] for p in picks] == [GALAXY_QUEST, PALM_SPRINGS, SAFETY]
    assert all(p["reason"] == agent_graph.FALLBACK_REASON for p in picks)
    [trace] = tracer.named("what-should-i-watch")
    assert trace["level"] == "WARNING"
    assert trace["metadata"]["fallback"] is True


def test_an_answer_of_only_made_up_movies_gives_the_best_matches(as_user, chat):
    chat.script = [
        constraints("something good"),
        [tool_use("get_recommendations")],
        answer((INTERSTELLAR, "Never recommended.")),
    ]
    picks = ask(as_user(DANA), "something good").json()["picks"]
    assert [p["tmdb_id"] for p in picks] == [GALAXY_QUEST, PALM_SPRINGS, SAFETY]


def test_tools_stop_waiting_to_leave_time_for_the_answer(as_user, chat, catalog, monkeypatch):
    # The tools get at most half a second here.
    monkeypatch.setattr(agent_graph, "ANSWER_RESERVE", agent_graph.BUDGET_SECONDS - 0.5)
    catalog.delay = 1.5
    chat.script = [
        constraints("something good"),
        [tool_use("get_recommendations")],
        answer(),
    ]
    started = time.monotonic()
    assert_problem(ask(as_user(DANA), "something good"), 503, "agent_unavailable")
    assert time.monotonic() - started < 1.4
    [result] = tool_results(chat.calls[2])["get_recommendations"]
    assert result["is_error"] is True
    assert "Timed out" in result["content"]["error"]


def test_a_slower_call_is_not_cut_off_when_a_faster_one_finishes(as_user, chat, catalog):
    # Each catalog call takes 0.2 s: the profile needs one, the recommendations two. Both
    # share the turn's time, which is seconds; the faster one finishing does not end it.
    catalog.delay = 0.2
    chat.script = [
        constraints("something good"),
        [tool_use("get_taste_profile"), tool_use("get_recommendations")],
        answer((GALAXY_QUEST, "Good.")),
    ]
    assert ask(as_user(DANA), "something good").status_code == 200
    results = tool_results(chat.calls[2])
    assert results["get_taste_profile"][0]["is_error"] is False
    assert results["get_recommendations"][0]["is_error"] is False


def test_at_most_eight_tool_calls_run_in_one_turn(as_user, chat):
    chat.script = [
        constraints("something good"),
        [tool_use("search_movies", query=f"movie {n}") for n in range(10)],
        answer(),
    ]
    ask(as_user(DANA), "something good")
    searches = tool_results(chat.calls[2])["search_movies"]
    assert [s["is_error"] for s in searches] == [False] * 8 + [True] * 2


def test_bad_tool_input_is_reported_to_the_model(as_user, chat):
    chat.script = [
        constraints("something good"),
        [tool_use("get_recommendations", max_runtime="two hours"), tool_use("no_such_tool")],
        answer(),
    ]
    ask(as_user(DANA), "something good")
    results = tool_results(chat.calls[2])
    assert results["get_recommendations"][0]["is_error"] is True
    assert results["no_such_tool"][0]["is_error"] is True


def test_a_filter_that_does_not_exist_is_an_error_not_ignored(as_user, chat, catalog):
    chat.script = [
        constraints("something good"),
        [tool_use("get_recommendations", genres=["Comedy"], min_rating=8)],
        answer(),
    ]
    ask(as_user(DANA), "something good")
    [result] = tool_results(chat.calls[2])["get_recommendations"]
    assert result["is_error"] is True
    assert "min_rating" in result["content"]["error"]
    assert catalog.filters == []


def test_a_repeated_call_is_not_run_again(as_user, chat, catalog, recommender, tracer):
    chat.script = [
        constraints("something good"),
        [tool_use("get_recommendations", genres=["Comedy"])],
        [
            tool_use("get_recommendations", genres=["Comedy"]),
            tool_use("get_recommendations", genres=["Drama"]),
        ],
        answer((GALAXY_QUEST, "Good.")),
    ]
    ask(as_user(DANA), "something good")
    assert len(recommender.ranks) == 2
    assert catalog.filters == [{"genres": ["Comedy"]}, {"genres": ["Drama"]}]
    repeated, new = tool_results(chat.calls[3])["get_recommendations"]
    assert repeated["is_error"] is True
    assert "Same call as before" in repeated["content"]["error"]
    assert new["is_error"] is False


def test_the_same_call_twice_in_one_turn_runs_once(as_user, chat, recommender):
    chat.script = [
        constraints("French movies", languages=["fr"]),
        [
            tool_use("get_recommendations", languages=["fr"], limit=15),
            tool_use("get_recommendations", limit=15, languages=["fr"]),
        ],
        answer((GALAXY_QUEST, "Good.")),
    ]
    ask(as_user(DANA), "Best french movies")
    assert len(recommender.ranks) == 1
    first, repeated = tool_results(chat.calls[2])["get_recommendations"]
    assert first["is_error"] is False
    assert "Same call as before" in repeated["content"]["error"]


def test_japanese_and_philosophical_filters_by_language_not_by_likeness(
    as_user, chat, catalog, recommender
):
    chat.script = [
        constraints(
            "a philosophical Japanese movie with an interesting plot",
            languages=["ja"],
            mood="philosophical",
        ),
        [tool_use("get_taste_profile"), tool_use("get_recommendations", languages=["ja"])],
        answer((GALAXY_QUEST, "Good. You gave Arrival 5 stars.")),
    ]
    response = ask(as_user(DANA), "a philosophical movie with an interesting plot. japanese")
    assert response.status_code == 200, response.text
    assert '"languages": [\n  "ja"\n ]' in chat.calls[1]["system"]
    assert catalog.filters == [{"languages": ["ja"]}]
    assert recommender.ranks[0]["body"]["like"] == []


def test_over_two_hours_is_a_minimum_runtime(as_user, chat, catalog):
    chat.script = [
        constraints(
            "science fiction, lighthearted, over 2 hours",
            genres=["Science Fiction"],
            min_runtime=120,
        ),  # fmt: skip
        [tool_use("get_recommendations", genres=["Science Fiction"], min_runtime=120)],
        answer((INTERSTELLAR, "Long and warm.")),
    ]
    catalog.filtered = [INTERSTELLAR]
    ask(as_user(DANA), "sci fi lighthearted, over 2 hours")
    assert '"min_runtime": 120' in chat.calls[1]["system"]
    assert catalog.filters == [{"genres": ["Science Fiction"], "min_runtime": ["120"]}]


def test_the_parse_prompt_counts_countries_languages_and_best_of_as_about_movies():
    # Claude decides; the prompt is what tells it. Checked with real requests in the plan.
    prompt = agent_graph.PARSE_SYSTEM
    for words in ("language", "country", "best"):
        assert words in prompt
    assert '"French": fr' in prompt


def test_the_language_filter_is_about_the_language_spoken_not_the_production():
    # "French movies" should not bring an English film made by a French company.
    assert "main languages" in agent_graph.PARSE_SYSTEM
    assert "original language" not in agent_graph.PARSE_SYSTEM


def test_languages_claude_gets_wrong_are_left_out(as_user, chat):
    chat.script = [
        [tool_use("set_constraints", summary="French", languages=["fr", "French", "JA"])],
        [tool_use("get_recommendations", languages=["fr"])],
        answer((GALAXY_QUEST, "Good.")),
    ]
    ask(as_user(DANA), "Best french movies")
    assert '"languages": [\n  "fr"\n ]' in chat.calls[1]["system"]


def test_constraints_claude_gets_wrong_are_left_out_not_a_failure(as_user, chat, catalog):
    chat.script = [
        [
            tool_use(
                "set_constraints",
                like_titles=["A", "B", "C", "D"],
                genres=["Comedy", "Feel-good"],
                min_year="the nineties",
                max_runtime=120,
            )
        ],
        [tool_use("get_recommendations", genres=["Comedy"], max_runtime=120)],
        answer((GALAXY_QUEST, "Good.")),
    ]
    response = ask(as_user(DANA), "a feel-good comedy")
    assert response.status_code == 200, response.text
    # No summary given: the request itself is shown.
    assert response.json()["summary"] == "a feel-good comedy"
    agent = chat.calls[1]["system"]
    assert '"genres": [\n  "Comedy"\n ]' in agent
    assert '"like_titles": [\n  "A",\n  "B",\n  "C"\n ]' in agent
    assert "min_year" not in agent


def test_malformed_picks_are_left_out_and_the_rest_kept(as_user, chat):
    chat.script = [
        constraints("something good"),
        [tool_use("get_recommendations")],
        [
            tool_use(
                "answer",
                picks=[
                    {"tmdb_id": "Galaxy Quest", "reason": "Not an id."},
                    {"tmdb_id": PALM_SPRINGS},
                    *({"tmdb_id": SAFETY, "reason": f"Good {n}."} for n in range(9)),
                ],
            )
        ],
    ]
    picks = ask(as_user(DANA), "something good").json()["picks"]
    assert [(p["tmdb_id"], p["reason"]) for p in picks] == [(SAFETY, "Good 0.")]


def test_the_last_turn_must_answer(as_user, chat, monkeypatch):
    monkeypatch.setattr(agent_graph, "MAX_TURNS", 3)
    chat.script = [
        constraints("something good"),
        [tool_use("get_recommendations")],
        [tool_use("search_movies", query="Arrival")],
        answer((GALAXY_QUEST, "Good.")),
    ]
    body = ask(as_user(DANA), "something good").json()
    assert [p["tmdb_id"] for p in body["picks"]] == [GALAXY_QUEST]
    assert chat.calls[-1]["tool_choice"] == {"type": "tool", "name": "answer"}


def test_with_little_time_left_the_model_must_answer(as_user, chat, monkeypatch):
    # Left after the parse and the first turn: less than the reserve for the answer.
    monkeypatch.setattr(agent_graph, "ANSWER_RESERVE", agent_graph.BUDGET_SECONDS - 0.5)
    chat.script = [
        constraints("something good"),
        [tool_use("get_recommendations")],
        answer((GALAXY_QUEST, "Good.")),
    ]
    chat.delay = 0.3
    ask(as_user(DANA), "something good")
    assert chat.calls[1]["tool_choice"] == {"type": "any"}
    assert chat.calls[2]["tool_choice"] == {"type": "tool", "name": "answer"}
    assert all(call["timeout"] <= agent_graph.CALL_TIMEOUT for call in chat.calls)


def test_the_whole_request_has_a_time_limit(as_user, chat, monkeypatch, tracer):
    monkeypatch.setattr(agent_graph, "BUDGET_SECONDS", 0.5)
    chat.delay = 0.6
    chat.script = [constraints("something good"), [tool_use("get_recommendations")]]
    assert_problem(ask(as_user(DANA), "something good"), 504, "agent_timeout")
    [trace] = tracer.named("what-should-i-watch")
    assert trace["level"] == "ERROR"


def test_bedrock_too_slow_is_a_timeout(as_user, chat):
    chat.script = [ChatTimeout("APITimeoutError")]
    assert_problem(ask(as_user(DANA)), 504, "agent_timeout")


def test_bedrock_down_is_a_problem_and_traced(as_user, chat, tracer):
    chat.script = [ChatUnavailable("ThrottlingException")]
    assert_problem(ask(as_user(DANA)), 503, "agent_unavailable")
    [trace] = tracer.named("what-should-i-watch")
    assert trace["level"] == "ERROR"
    assert "ThrottlingException" in trace["status_message"]


def test_a_request_that_is_not_about_movies_is_refused(as_user, chat):
    chat.script = [constraints("not about movies", off_topic=True)]
    response = ask(as_user(DANA), "write my homework")
    assert_problem(response, 422, "not_a_movie_request")
    assert len(chat.calls) == 1


def test_a_signed_out_user_cannot_ask(app, chat):
    assert_problem(ask(TestClient(app)), 401, "not_signed_in")
    assert chat.calls == []


def test_under_ten_ratings_the_model_is_not_called(as_user, chat, users_ratings):
    users_ratings.ratings = {ARRIVAL: 5, HER: 4}
    response = ask(as_user(DANA))
    assert_problem(response, 409, "need_more_ratings")
    assert "8 more" in response.json()["detail"]
    assert chat.calls == []


def test_users_ratings_down_is_a_problem(as_user, users_ratings):
    users_ratings.down = True
    assert_problem(ask(as_user(DANA)), 503, "users_ratings_unavailable")


def test_at_most_a_few_requests_an_hour_failed_ones_included(as_user, chat):
    dana = as_user(DANA)
    for _ in range(3):
        chat.script = [ChatUnavailable("ThrottlingException")]
        assert_problem(ask(dana), 503, "agent_unavailable")
    response = ask(dana)
    assert_problem(response, 429, "too_many_requests")
    assert "3" in response.json()["detail"]


def test_all_users_together_are_limited_per_day(as_user, chat, app):
    app.state.settings.asks_per_day = 4
    chat.script = [ChatUnavailable("ThrottlingException")] * 5
    dana, lee = as_user(DANA), as_user(LEE)
    for _ in range(3):
        assert_problem(ask(dana), 503, "agent_unavailable")
    # Over their own limit: refused before the site's count, so it uses up nobody else's asks.
    assert_problem(ask(dana), 429, "too_many_requests")
    assert_problem(ask(lee), 503, "agent_unavailable")
    calls = len(chat.calls)
    assert_problem(ask(lee), 429, "daily_limit_reached")
    assert len(chat.calls) == calls

    # The next day the site may ask again.
    with Session(app.state.engine) as session:
        session.execute(update(DailyUsage).values(day=DailyUsage.day - timedelta(days=1)))
        session.commit()
    assert_problem(ask(lee), 503, "agent_unavailable")


@pytest.mark.parametrize("request_text", ["", "hi", "x" * 201])
def test_the_request_must_be_a_sensible_length(as_user, chat, request_text):
    assert_problem(ask(as_user(DANA), request_text), 422, "validation_error")
    assert chat.calls == []
