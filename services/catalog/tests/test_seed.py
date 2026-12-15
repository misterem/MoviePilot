import zipfile
from datetime import UTC, datetime, timedelta

import httpx2
import pytest

from catalog.seed import fill_languages, read_movielens_ids, seed
from catalog.tmdb import TmdbClient, TmdbError

NOW = datetime(2026, 12, 2, tzinfo=UTC)
MOVIE = {
    "title": "Amélie",
    "original_title": "Le Fabuleux Destin d'Amélie Poulain",
    "imdb_id": "tt0211915",
    "release_date": "2001-04-25",
    "runtime": 122,
    "genres": [{"id": 35, "name": "Comedy"}],
    "overview": "A shy waitress.",
    "poster_path": "/amelie.jpg",
    "vote_average": 7.9,
    "vote_count": 11000,
    "original_language": "fr",
    "spoken_languages": [
        {"english_name": "French", "iso_639_1": "fr", "name": "Français"},
        {"english_name": "Russian", "iso_639_1": "ru", "name": "Pусский"},
    ],
    "credits": {
        "cast": [{"name": f"Actor {n}"} for n in range(30)],
        "crew": [{"name": "Writer", "job": "Screenplay"}, {"name": "Jeunet", "job": "Director"}],
    },
}


class FakeTmdb:
    """Popular ids in pages, and details per id. An id can answer with an error status."""

    def __init__(self, pages, answers=None):
        self.pages = pages
        self.answers = answers or {}
        self.detail_calls = []

    def __call__(self, request):
        path = request.url.path.removeprefix("/3")
        if path == "/discover/movie":
            page = int(request.url.params["page"])
            results = [{"id": tmdb_id} for tmdb_id in self.pages[page - 1]]
            return httpx2.Response(200, json={"results": results, "total_pages": len(self.pages)})
        tmdb_id = int(path.removeprefix("/movie/"))
        self.detail_calls.append(tmdb_id)
        answer = self.answers.get(tmdb_id, MOVIE)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, int):
            return httpx2.Response(answer)
        return httpx2.Response(200, json={"id": tmdb_id, **answer})


def make_client(handler):
    return TmdbClient("secret-key", httpx2.MockTransport(handler), pause_seconds=0)


def run(app, fake, movielens, size=10, now=NOW):
    seed(app.state.engine, make_client(fake), movielens, size, now)


def test_the_most_popular_movies_also_in_movielens_are_stored(app, stored):
    run(app, FakeTmdb([[1, 2], [2, 3, 4]]), movielens={2, 3, 4, 99}, size=2)
    assert set(stored()) == {2, 3}


def test_details_are_stored(app, stored):
    run(app, FakeTmdb([[1]]), {1})
    movie = stored()[1]
    assert movie.title == "Amélie"
    assert movie.search_text == "amelie le fabuleux destin damelie poulain"
    assert (movie.year, movie.runtime, movie.director) == (2001, 122, "Jeunet")
    assert movie.genres == ["Comedy"]
    assert movie.original_language == "fr"
    assert movie.spoken_languages == ["fr", "ru"]
    assert len(movie.cast) == 10
    assert (movie.tmdb_score, movie.tmdb_votes) == (7.9, 11000)


def test_an_incomplete_movie_is_stored_without_the_missing_values(app, stored):
    empty = {
        "title": "Obscure", "release_date": "", "runtime": 0, "imdb_id": "", "overview": "",
        "vote_average": 0.0, "vote_count": 0, "genres": None, "credits": None,
    }  # fmt: skip
    run(app, FakeTmdb([[1, 2]], {1: empty, 2: {"title": "Bare"}}), {1, 2})
    for movie in stored().values():
        assert movie.genres == movie.cast == movie.spoken_languages == []
        for field in ("year", "runtime", "imdb_id", "overview", "director", "tmdb_score"):
            assert getattr(movie, field) is None


def test_a_movie_without_a_title_or_gone_from_tmdb_is_skipped(app, stored):
    run(app, FakeTmdb([[1, 2, 3]], {1: {"title": ""}, 2: 404}), {1, 2, 3})
    assert set(stored()) == {3}


@pytest.mark.parametrize(
    "answer", [500, 429, httpx2.ConnectError("down"), httpx2.DecodingError("corrupt")]
)
def test_tmdb_going_down_keeps_what_was_saved_and_a_rerun_continues(
    app, stored, monkeypatch, answer
):
    monkeypatch.setattr("catalog.seed.BATCH", 2)
    fake = FakeTmdb([[1, 2, 3, 4]], {3: answer})
    with pytest.raises(TmdbError):
        run(app, fake, {1, 2, 3, 4})
    assert set(stored()) == {1, 2}

    back_up = FakeTmdb([[1, 2, 3, 4]])
    run(app, back_up, {1, 2, 3, 4}, now=NOW + timedelta(hours=1))
    assert sorted(back_up.detail_calls) == [3, 4]
    assert set(stored()) == {1, 2, 3, 4}


def test_a_short_failure_is_retried(app, stored):
    fake = FakeTmdb([[1]])
    failures = iter([httpx2.Response(503), httpx2.Response(429)])

    def flaky(request):
        return next(failures, None) or fake(request)

    run(app, flaky, {1})
    assert set(stored()) == {1}


def test_an_old_movie_is_refreshed_and_keeps_its_omdb_scores(app, stored, add_movie):
    add_movie(1, "Old title", tmdb_fetched_at=NOW - timedelta(days=31), imdb_rating=8.3,
              imdb_id="tt0211915", omdb_fetched_at=NOW,
              imdb_languages=["French"], main_language="fr")  # fmt: skip
    run(app, FakeTmdb([[1]]), {1})
    assert stored()[1].title == "Amélie"
    assert stored()[1].imdb_rating == 8.3
    assert (stored()[1].imdb_languages, stored()[1].main_language) == (["French"], "fr")


def test_a_corrected_imdb_id_drops_the_scores_of_the_old_one(app, stored, add_movie):
    add_movie(1, "Old title", tmdb_fetched_at=NOW - timedelta(days=31), imdb_rating=8.3,
              imdb_id="tt9", omdb_attempted_at=NOW, omdb_fetched_at=NOW,
              imdb_languages=["Korean"], main_language="ko")  # fmt: skip
    run(app, FakeTmdb([[1]]), {1})
    movie = stored()[1]
    assert movie.imdb_id == "tt0211915"
    assert movie.imdb_rating is movie.omdb_attempted_at is movie.omdb_fetched_at is None
    assert movie.imdb_languages is movie.main_language is None


def test_a_stored_movie_that_is_no_longer_popular_is_refreshed(app, stored, add_movie):
    add_movie(9, "Old title", tmdb_fetched_at=NOW - timedelta(days=31))
    run(app, FakeTmdb([[1]]), {1})
    assert stored()[9].title == "Amélie"


def test_people_and_genres_without_a_name_are_left_out(app, stored):
    movie = MOVIE | {
        "genres": [{"id": 1}],
        "credits": {"cast": [{}, {"name": "Tautou"}], "crew": [{"job": "Director"}]},
    }
    run(app, FakeTmdb([[1]], {1: movie}), {1})
    assert (stored()[1].genres, stored()[1].cast) == ([], ["Tautou"])
    assert stored()[1].director is None


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(200, json={"results": [None], "total_pages": None}),
        httpx2.Response(401, json={"status_message": "Invalid API key"}),
        httpx2.Response(200, text="<html>"),
        httpx2.Response(200, json=[]),
        httpx2.Response(200, json={"results": None}),
    ],
)
def test_unusable_answers_stop_the_seed_without_showing_the_key(app, stored, answer):
    with pytest.raises(TmdbError) as error:
        run(app, lambda request: answer, {1})
    assert "secret-key" not in str(error.value)
    assert stored() == {}


def test_movielens_ids_are_read_from_the_archive(tmp_path):
    archive = tmp_path / "ml.zip"
    with zipfile.ZipFile(archive, "w") as files:
        files.writestr("ml-32m/links.csv", "movieId,imdbId,tmdbId\n1,0114709,862\n2,0113497,\n")
    assert read_movielens_ids(archive) == {862}


def test_a_recent_movie_without_a_language_is_fetched_again(app, stored, add_movie):
    add_movie(1, "Old title", tmdb_fetched_at=NOW)
    add_movie(2, "Recent", tmdb_fetched_at=NOW, original_language="en", spoken_languages=["en"])
    fake = FakeTmdb([[1, 2]])
    run(app, fake, {1, 2})
    assert fake.detail_calls == [1]
    assert stored()[1].original_language == "fr"


def test_a_recent_movie_without_spoken_languages_is_fetched_again(app, stored, add_movie):
    add_movie(1, "Not fetched yet", tmdb_fetched_at=NOW, original_language="fr")
    add_movie(2, "TMDB lists none", tmdb_fetched_at=NOW, original_language="it",
              spoken_languages=[])  # fmt: skip
    fake = FakeTmdb([[1, 2]])
    run(app, fake, {1, 2})
    assert fake.detail_calls == [1]
    assert stored()[1].spoken_languages == ["fr", "ru"]


@pytest.mark.parametrize(
    ("spoken", "codes"),
    [
        ([{"iso_639_1": "en"}, {"iso_639_1": "fr"}, {"iso_639_1": "it"}], ["en", "fr", "it"]),
        ([{"iso_639_1": "xx", "english_name": "No Language"}], []),
        ([{"iso_639_1": "EN"}, {"iso_639_1": "eng"}, {}, None, {"iso_639_1": 7}], []),
        ([{"iso_639_1": "en"}, {"iso_639_1": "en"}], ["en"]),
        ([], []),
        (None, []),
        ("en", []),
    ],
)
def test_spoken_languages_keep_only_iso_codes_in_tmdb_order(app, stored, spoken, codes):
    run(app, FakeTmdb([[1]], {1: MOVIE | {"spoken_languages": spoken}}), {1})
    assert stored()[1].spoken_languages == codes


def test_filling_languages_fetches_only_the_movies_without_one(app, stored, add_movie):
    add_movie(1, "Old title", tmdb_fetched_at=NOW, imdb_id="tt0211915", imdb_rating=8.3)
    add_movie(2, "Has both", tmdb_fetched_at=NOW, original_language="en", spoken_languages=[])
    add_movie(3, "No spoken", tmdb_fetched_at=NOW, original_language="fr")
    fake = FakeTmdb([])
    fill_languages(app.state.engine, make_client(fake), NOW)
    assert fake.detail_calls == [1, 3]
    assert stored()[1].original_language == "fr"
    assert stored()[1].imdb_rating == 8.3
    assert stored()[3].spoken_languages == ["fr", "ru"]
    assert stored()[2].title == "Has both"


def test_filling_languages_stops_when_tmdb_is_down_and_a_rerun_continues(
    app, stored, add_movie, monkeypatch
):
    monkeypatch.setattr("catalog.seed.BATCH", 2)
    for tmdb_id in (1, 2, 3, 4):
        add_movie(tmdb_id, "Old title", tmdb_fetched_at=NOW, original_language="en")
    with pytest.raises(TmdbError):
        fill_languages(app.state.engine, make_client(FakeTmdb([], {3: 503})), NOW)
    assert [stored()[i].spoken_languages for i in (1, 2, 3, 4)] == [["fr", "ru"]] * 2 + [None] * 2

    back_up = FakeTmdb([])
    fill_languages(app.state.engine, make_client(back_up), NOW)
    assert back_up.detail_calls == [3, 4]
    assert all(movie.spoken_languages == ["fr", "ru"] for movie in stored().values())
