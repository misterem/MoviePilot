import json

import httpx2
import pytest

from omdb_enricher.enricher import CatalogClient, CatalogError, run
from omdb_enricher.omdb import OmdbClient, parse_scores

ARRIVAL = {
    "Response": "True",
    "imdbRating": "7.9",
    "Metascore": "81",
    "Language": "English, Mandarin, Russian",
}
NOTHING = {"imdb_rating": None, "metacritic": None, "languages": []}


class FakeCatalog:
    """Hands out movies once each, like the real one."""

    def __init__(self, count):
        self.waiting = [{"tmdb_id": n, "imdb_id": f"tt{n}"} for n in range(1, count + 1)]
        self.stored = {}

    def __call__(self, request):
        assert request.headers["Authorization"] == "Bearer secret"
        body = json.loads(request.content)
        if request.method == "POST":
            limit = body["limit"]
            movies, self.waiting = self.waiting[:limit], self.waiting[limit:]
            return httpx2.Response(200, json={"movies": movies, "remaining_today": 1})
        self.stored[int(request.url.path.split("/")[-1])] = body
        return httpx2.Response(204)


class FakeOmdb:
    """Answers per IMDb id; ARRIVAL for the rest."""

    def __init__(self, answers=None, everything=None):
        self.answers = answers or {}
        self.everything = everything
        self.calls = 0

    def __call__(self, request):
        self.calls += 1
        answer = self.everything or self.answers.get(request.url.params["i"], ARRIVAL)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, httpx2.Response):
            return answer
        return httpx2.Response(200, json=answer)


def start(catalog, omdb):
    return run(
        CatalogClient("http://catalog", "secret", httpx2.MockTransport(catalog)),
        OmdbClient("omdb-key", httpx2.MockTransport(omdb)),
    )


def test_scores_are_stored_until_catalog_hands_out_no_more():
    catalog = FakeCatalog(45)
    assert start(catalog, FakeOmdb()) is True
    assert len(catalog.stored) == 45
    assert catalog.stored[1] == {
        "imdb_rating": 7.9,
        "metacritic": 81,
        "languages": ["English", "Mandarin", "Russian"],
    }


@pytest.mark.parametrize("error", ["Movie not found!", "Incorrect IMDb ID."])
def test_a_movie_omdb_does_not_have_is_stored_without_scores(error):
    catalog = FakeCatalog(1)
    start(catalog, FakeOmdb(everything={"Response": "False", "Error": error}))
    assert catalog.stored == {1: NOTHING}


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.ReadTimeout("slow"),
        httpx2.DecodingError("corrupt"),
        httpx2.Response(200, json=[]),
        httpx2.Response(500, json={}),
        httpx2.Response(503, text="<html>"),
        {"Response": "False", "Error": "Error getting data."},
    ],
)
def test_a_failed_call_is_skipped_and_the_rest_continue(answer):
    catalog = FakeCatalog(3)
    assert start(catalog, FakeOmdb({"tt2": answer})) is True
    assert set(catalog.stored) == {1, 3}


def test_movies_that_always_fail_do_not_stop_the_job():
    failure = {"Response": "False", "Error": "Error getting data."}
    catalog = FakeCatalog(12)
    assert start(catalog, FakeOmdb({f"tt{n}": failure for n in range(1, 9)})) is True
    assert set(catalog.stored) == {9, 10, 11, 12}


def test_the_job_stops_when_omdb_is_down():
    catalog, omdb = FakeCatalog(20), FakeOmdb(everything=httpx2.ConnectError("down"))
    assert start(catalog, omdb) is False
    assert omdb.calls == 5
    assert catalog.stored == {}


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, "Request limit reached!"),
        (200, "Request limit reached!"),
        (401, "Invalid API key!"),
    ],
)
def test_the_job_stops_at_once_when_omdb_refuses(status, error, capsys):
    body = {"Response": "False", "Error": error}
    catalog, omdb = FakeCatalog(20), FakeOmdb({"tt3": httpx2.Response(status, json=body)})
    assert start(catalog, omdb) is False
    assert set(catalog.stored) == {1, 2}
    assert omdb.calls == 3
    assert "omdb-key" not in capsys.readouterr().out


@pytest.mark.parametrize(
    "answer",
    [httpx2.ConnectError("down"), httpx2.DecodingError("corrupt"), httpx2.Response(401)],
)
def test_the_job_stops_before_calling_omdb_when_catalog_fails(answer):
    def catalog(request):
        if isinstance(answer, Exception):
            raise answer
        return answer

    omdb = FakeOmdb()
    with pytest.raises(CatalogError):
        start(catalog, omdb)
    assert omdb.calls == 0


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"imdbRating": "N/A", "Metascore": "N/A"},
        {"imdbRating": None, "Metascore": None},
        {"imdbRating": "nan", "Metascore": "999"},
        {"imdbRating": [], "Metascore": ["81"]},
    ],
)
def test_missing_scores_are_empty(body):
    assert parse_scores(body) == NOTHING


@pytest.mark.parametrize(
    ("language", "names"),
    [
        ("Korean, English", ["Korean", "English"]),
        ("  French ,Russian,, English ", ["French", "Russian", "English"]),
        ("English, English", ["English"]),
        ("N/A", []),
        ("None", []),
        ("", []),
        (None, []),
        (["English"], []),
        ("English, " + "x" * 41, ["English"]),
    ],
)
def test_languages_keep_imdb_order_and_leave_out_what_is_not_a_language(language, names):
    assert parse_scores({"Language": language})["languages"] == names


def test_at_most_twenty_languages_are_kept():
    many = ", ".join(f"Language {n}" for n in range(30))
    assert len(parse_scores({"Language": many})["languages"]) == 20
