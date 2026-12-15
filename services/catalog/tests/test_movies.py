import pytest


def titles(client, **params):
    response = client.get("/movies", params=params)
    assert response.status_code == 200
    return [movie["title"] for movie in response.json()["items"]]


def test_the_most_voted_movies_come_first(client, add_movie):
    add_movie(1, "Small", tmdb_votes=10)
    add_movie(2, "Big", tmdb_votes=900)
    assert titles(client) == ["Big", "Small"]


def test_movies_can_be_sorted_and_missing_values_come_last(client, add_movie):
    add_movie(1, "Unknown", tmdb_votes=99)
    add_movie(2, "Old but great", year=1972, imdb_rating=9.2)
    add_movie(3, "New", year=2020, imdb_rating=6.0)
    assert titles(client, sort="newest") == ["New", "Old but great", "Unknown"]
    assert titles(client, sort="imdb") == ["Old but great", "New", "Unknown"]


def test_pages_cover_every_movie_once(client, add_movie):
    for tmdb_id in range(1, 6):
        add_movie(tmdb_id, f"Movie {tmdb_id}")
    pages = [titles(client, page=page, page_size=2) for page in (1, 2, 3, 4)]
    assert [len(page) for page in pages] == [2, 2, 1, 0]
    assert len({title for page in pages for title in page}) == 5
    assert client.get("/movies").json()["total"] == 5


@pytest.mark.parametrize("query", ["amelie", "AMÉLIE", "  poulain amelie ", "lie"])
def test_search_ignores_accents_case_and_word_order(client, add_movie, query):
    add_movie(1, "Amélie", search_text="amelie le fabuleux destin d'amelie poulain")
    add_movie(2, "Heat")
    assert titles(client, query=query) == ["Amélie"]


@pytest.mark.parametrize(
    ("query", "title"),
    [
        ("wall-e", "WALL·E"),
        ("WALL·E", "WALL·E"),
        ("oceans", "Ocean's Eleven"),
        ("ocean’s", "Ocean's Eleven"),
        ("spider man", "Spider-Man"),
    ],
)
def test_search_ignores_punctuation(client, add_movie, query, title):
    add_movie(1, title)
    add_movie(2, "Heat")
    assert titles(client, query=query) == [title]


@pytest.mark.parametrize(
    ("query", "title", "popular"),
    [
        ("wall-e", "WALL·E", "The Wolf of Wall Street"),
        ("E.T.", "E.T. the Extra-Terrestrial", "The Two Towers"),
        ("dark kni", "The Dark Knight", "Knights in the Dark"),
    ],
)
def test_the_words_in_order_come_before_more_popular_movies(
    client, add_movie, query, title, popular
):
    add_movie(1, popular, tmdb_votes=900)
    add_movie(2, title, tmdb_votes=10)
    assert titles(client, query=query) == [title, popular]


@pytest.mark.parametrize("query", ["%", "_", "\\"])
def test_search_for_only_punctuation_finds_nothing(client, add_movie, query):
    add_movie(1, "Heat")
    assert titles(client, query=query) == []


def test_movies_can_be_filtered_by_genre(client, add_movie):
    add_movie(1, "Heat", genres=["Crime", "Drama"])
    add_movie(2, "Airplane!", genres=["Comedy"])
    assert titles(client, genre="Crime") == ["Heat"]
    assert titles(client, genre="Western") == []
    assert client.get("/genres").json() == ["Comedy", "Crime", "Drama"]


def test_movies_can_be_asked_for_by_id(client, add_movie):
    add_movie(1, "Wanted", tmdb_votes=10)
    add_movie(2, "Other", tmdb_votes=900)
    add_movie(3, "Also wanted", tmdb_votes=500)
    assert titles(client, ids=[1, 3, 999]) == ["Also wanted", "Wanted"]


@pytest.mark.parametrize("ids", [["0"], ["abc"], ["2147483648"], [str(n) for n in range(1, 102)]])
def test_ids_must_be_valid_and_at_most_100(client, ids):
    response = client.get("/movies", params={"ids": ids})
    assert response.status_code == 422


def test_a_movie_has_all_its_details(client, add_movie):
    add_movie(
        949, "Heat", year=1995, runtime=170, genres=["Crime"], director="Michael Mann",
        cast=["Al Pacino"], overview="A thief.", poster_path="/heat.jpg", imdb_id="tt0113277",
        tmdb_score=7.9, imdb_rating=8.3, metacritic=76, original_language="en",
        spoken_languages=["en", "es"], imdb_languages=["English", "Spanish"],
    )  # fmt: skip
    assert client.get("/movies/949").json() == {
        "tmdb_id": 949, "title": "Heat", "year": 1995, "runtime": 170, "genres": ["Crime"],
        "director": "Michael Mann", "cast": ["Al Pacino"], "overview": "A thief.",
        "poster_path": "/heat.jpg", "imdb_id": "tt0113277", "tmdb_score": 7.9,
        "imdb_rating": 8.3, "metacritic": 76, "original_language": "en",
        "spoken_languages": ["en", "es"], "imdb_languages": ["English", "Spanish"],
    }  # fmt: skip


def test_an_incomplete_movie_is_still_shown(client, add_movie):
    add_movie(1, "Obscure")
    movie = client.get("/movies/1").json()
    assert movie["title"] == "Obscure"
    assert movie["poster_path"] is movie["imdb_rating"] is movie["overview"] is None
    assert movie["spoken_languages"] == movie["imdb_languages"] == []


def test_an_unknown_movie_is_a_problem(client):
    response = client.get("/movies/404")
    assert response.status_code == 404
    assert response.json()["type"] == "urn:moviepilot:problem:movie_not_found"


@pytest.mark.parametrize("url", ["/movies?query=%00", "/movies?genre=%00", "/movies/99999999999"])
def test_values_the_database_cannot_hold_are_rejected(client, url):
    assert client.get(url).status_code == 422


def ids(client, **params):
    response = client.get("/movies/ids", params=params)
    assert response.status_code == 200, response.text
    return response.json()["ids"]


def test_every_movie_id_most_voted_first(client, add_movie):
    add_movie(1, "Small", tmdb_votes=10)
    add_movie(2, "Big", tmdb_votes=900)
    assert ids(client) == [2, 1]


def test_ids_can_be_filtered_by_year_and_runtime(client, add_movie):
    add_movie(1, "Short and old", year=1985, runtime=95)
    add_movie(2, "Long", year=2010, runtime=170)
    add_movie(3, "Short and new", year=2015, runtime=110)
    add_movie(4, "Unknown runtime and year")
    assert ids(client, max_runtime=120) == [1, 3]
    assert ids(client, min_year=2000) == [2, 3]
    assert ids(client, max_year=1999) == [1]
    assert ids(client, min_year=2000, max_year=2012, max_runtime=180) == [2]
    assert ids(client, min_runtime=100) == [2, 3]
    assert ids(client, min_runtime=100, max_runtime=120) == [3]


def test_ids_can_be_filtered_by_any_of_some_languages(client, add_movie):
    add_movie(1, "Departures", original_language="ja")
    add_movie(2, "Amélie", original_language="fr")
    add_movie(3, "Heat", original_language="en")
    add_movie(4, "Unknown language")
    assert ids(client, languages=["ja"]) == [1]
    assert sorted(ids(client, languages=["ja", "fr"])) == [1, 2]


def test_the_language_filter_uses_the_main_language_when_it_is_known(client, add_movie):
    add_movie(1, "Léon", original_language="fr", main_language="en")
    add_movie(2, "Amélie", original_language="fr", main_language="fr")
    add_movie(3, "Not fetched from OMDB yet", original_language="fr")
    assert sorted(ids(client, languages=["fr"])) == [2, 3]
    assert ids(client, languages=["en"]) == [1]


def test_ids_can_be_filtered_by_any_of_some_genres_and_none_of_others(client, add_movie):
    add_movie(1, "Heat", genres=["Crime", "Drama"])
    add_movie(2, "Airplane!", genres=["Comedy"])
    add_movie(3, "Scream", genres=["Comedy", "Horror"])
    add_movie(4, "Alien", genres=["Horror", "Science Fiction"])
    assert sorted(ids(client, genres=["Comedy", "Crime"])) == [1, 2, 3]
    assert sorted(ids(client, exclude_genres=["Horror"])) == [1, 2]
    assert ids(client, genres=["Comedy"], exclude_genres=["Horror"]) == [2]


@pytest.mark.parametrize(
    "params",
    [
        {"max_runtime": 0},
        {"min_runtime": 0},
        {"min_year": 1800},
        {"max_year": 3000},
        {"genres": ["\x00"]},
        {"languages": ["Japanese"]},
    ],
)
def test_filters_out_of_range_are_rejected(client, params):
    assert client.get("/movies/ids", params=params).status_code == 422
