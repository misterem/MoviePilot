import json
from datetime import datetime

import httpx2
import pytest
from fastapi.testclient import TestClient

ARRIVAL = 329865
HER = 152601


def assert_problem(response, status, code):
    assert response.status_code == status
    assert response.json()["type"] == f"urn:moviepilot:problem:{code}"


def my_movies(client) -> dict[str, list[int] | dict[int, int]]:
    """The answer of GET /me/movies, reduced to ids (and stars for ratings)."""
    body = client.get("/me/movies").json()
    return {
        "ratings": {r["tmdb_id"]: r["stars"] for r in body["ratings"]},
        "watchlist": [w["tmdb_id"] for w in body["watchlist"]],
        "not_seen": [n["tmdb_id"] for n in body["not_seen"]],
    }


@pytest.fixture
def dana(sign_in):
    return sign_in("dana")


def test_a_new_account_has_nothing(dana):
    assert dana.get("/me/movies").json() == {"ratings": [], "watchlist": [], "not_seen": []}


def test_rate_change_and_remove(dana):
    response = dana.put(f"/me/ratings/{ARRIVAL}", json={"stars": 4})
    assert response.status_code == 200
    assert response.json()["tmdb_id"] == ARRIVAL
    assert response.json()["stars"] == 4
    dana.put(f"/me/ratings/{ARRIVAL}", json={"stars": 5})
    assert my_movies(dana)["ratings"] == {ARRIVAL: 5}
    assert dana.delete(f"/me/ratings/{ARRIVAL}").status_code == 204
    assert my_movies(dana)["ratings"] == {}


def test_removing_what_is_not_there_is_fine(dana):
    for path in ["ratings", "watchlist", "not-seen"]:
        assert dana.delete(f"/me/{path}/{ARRIVAL}").status_code == 204


@pytest.mark.parametrize("stars", [0, 6, 2.5, None, "4"])
def test_stars_are_1_to_5(dana, stars):
    assert_problem(
        dana.put(f"/me/ratings/{ARRIVAL}", json={"stars": stars}), 422, "validation_error"
    )


@pytest.mark.parametrize("tmdb_id", ["0", "-1", "2147483648", "abc"])
def test_a_movie_id_must_be_a_positive_32_bit_number(dana, tmdb_id):
    assert_problem(dana.put(f"/me/watchlist/{tmdb_id}"), 422, "validation_error")


def test_newest_first(dana):
    dana.put(f"/me/ratings/{ARRIVAL}", json={"stars": 5})
    dana.put(f"/me/ratings/{HER}", json={"stars": 3})
    assert list(my_movies(dana)["ratings"]) == [HER, ARRIVAL]


def test_watchlist_add_twice_and_remove(dana):
    assert dana.put(f"/me/watchlist/{ARRIVAL}").status_code == 204
    assert dana.put(f"/me/watchlist/{ARRIVAL}").status_code == 204
    assert my_movies(dana)["watchlist"] == [ARRIVAL]
    dana.delete(f"/me/watchlist/{ARRIVAL}")
    assert my_movies(dana)["watchlist"] == []


def test_haven_t_seen_is_stored(dana):
    assert dana.put(f"/me/not-seen/{ARRIVAL}").status_code == 204
    assert my_movies(dana)["not_seen"] == [ARRIVAL]


def test_a_rating_clears_haven_t_seen_and_the_watchlist(dana):
    dana.put(f"/me/not-seen/{ARRIVAL}")
    dana.put(f"/me/watchlist/{ARRIVAL}")
    dana.put(f"/me/watchlist/{HER}")
    dana.put(f"/me/ratings/{ARRIVAL}", json={"stars": 4})
    assert my_movies(dana) == {"ratings": {ARRIVAL: 4}, "watchlist": [HER], "not_seen": []}


def test_haven_t_seen_cannot_replace_a_rating(dana):
    dana.put(f"/me/ratings/{ARRIVAL}", json={"stars": 4})
    assert_problem(dana.put(f"/me/not-seen/{ARRIVAL}"), 409, "already_rated")
    assert my_movies(dana)["ratings"] == {ARRIVAL: 4}


def test_a_rated_movie_can_go_on_the_watchlist_to_see_again(dana):
    dana.put(f"/me/ratings/{ARRIVAL}", json={"stars": 4})
    dana.put(f"/me/watchlist/{ARRIVAL}")
    assert my_movies(dana)["watchlist"] == [ARRIVAL]


def test_accounts_do_not_see_each_other(sign_in):
    dana, lee = sign_in("dana"), sign_in("lee")
    dana.put(f"/me/ratings/{ARRIVAL}", json={"stars": 5})
    dana.put(f"/me/watchlist/{HER}")
    assert my_movies(lee) == {"ratings": {}, "watchlist": [], "not_seen": []}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/me/movies"),
        ("PUT", f"/me/ratings/{ARRIVAL}"),
        ("DELETE", f"/me/ratings/{ARRIVAL}"),
        ("PUT", f"/me/watchlist/{ARRIVAL}"),
        ("DELETE", f"/me/watchlist/{ARRIVAL}"),
        ("PUT", f"/me/not-seen/{ARRIVAL}"),
        ("DELETE", f"/me/not-seen/{ARRIVAL}"),
    ],
)
def test_every_my_movies_endpoint_needs_a_session(client, method, path):
    response = client.request(method, path, json={"stars": 4})
    assert_problem(response, 401, "not_signed_in")


def test_everything_survives_a_restart(sign_in, make_app):
    dana = sign_in("dana")
    dana.put(f"/me/ratings/{ARRIVAL}", json={"stars": 5})
    dana.put(f"/me/watchlist/{HER}")
    dana.put(f"/me/not-seen/{1}")
    restarted = TestClient(make_app(), cookies=dana.cookies)
    assert my_movies(restarted) == {"ratings": {ARRIVAL: 5}, "watchlist": [HER], "not_seen": [1]}


# Recompute


def test_a_rating_asks_the_recommender_to_recompute_with_all_ratings(dana, recommender):
    dana.put(f"/me/ratings/{ARRIVAL}", json={"stars": 5})
    dana.put(f"/me/ratings/{HER}", json={"stars": 2})
    user_id = dana.get("/me").json()["id"]
    call = recommender.calls[-1]
    assert call.method == "POST"
    assert str(call.url) == f"http://recommender/profiles/{user_id}/recompute"
    assert call.headers["authorization"] == "Bearer test-internal-secret"
    ratings = json.loads(call.content)["ratings"]
    assert sorted((r["tmdb_id"], r["stars"]) for r in ratings) == [(HER, 2), (ARRIVAL, 5)]


def test_removing_a_rating_recomputes_too(dana, recommender):
    dana.put(f"/me/ratings/{ARRIVAL}", json={"stars": 5})
    dana.delete(f"/me/ratings/{ARRIVAL}")
    assert len(recommender.calls) == 2
    assert json.loads(recommender.calls[-1].content)["ratings"] == []


def test_each_recompute_says_when_the_ratings_were_read(dana, recommender):
    # The recommender keeps the newest, so calls that arrive out of order change nothing.
    dana.put(f"/me/ratings/{ARRIVAL}", json={"stars": 5})
    dana.delete(f"/me/ratings/{ARRIVAL}")
    dana.put(f"/me/ratings/{HER}", json={"stars": 3})
    times = [datetime.fromisoformat(json.loads(c.content)["as_of"]) for c in recommender.calls]
    assert all(t.tzinfo is not None for t in times)
    assert times == sorted(times) and len(set(times)) == 3


def test_watchlist_and_haven_t_seen_do_not_recompute(dana, recommender):
    dana.put(f"/me/watchlist/{ARRIVAL}")
    dana.put(f"/me/not-seen/{HER}")
    assert recommender.calls == []


@pytest.mark.parametrize(
    "answer",
    [
        404,
        500,
        httpx2.ConnectError("refused"),
        httpx2.ReadTimeout("slow"),
    ],
    ids=["no endpoint yet", "error", "down", "too slow"],
)
def test_a_rating_is_saved_when_the_recommender_fails(dana, recommender, answer, caplog):
    recommender.answer = answer
    response = dana.put(f"/me/ratings/{ARRIVAL}", json={"stars": 5})
    assert response.status_code == 200
    assert my_movies(dana)["ratings"] == {ARRIVAL: 5}
    assert "recompute failed" in caplog.text


def test_the_recompute_call_gives_up_within_2_seconds(app):
    """Each phase has its own limit; together they stay within 2 s. (The read limit applies per
    chunk, but a recompute answer is a single small chunk.)"""
    timeout = app.state.recommender.timeout
    assert timeout.connect + timeout.write + timeout.pool + timeout.read <= 2
