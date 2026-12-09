import io
import json

import boto3
import httpx2
import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber
from sqlalchemy import select
from sqlalchemy.orm import Session

from recommender import profiles
from recommender.embed import (
    MODEL_ID,
    BedrockEmbedder,
    CatalogClient,
    CatalogUnavailable,
    EmbeddingUnavailable,
    WordsEmbedder,
    movie_text,
    run,
)
from recommender.models import DIMENSIONS, MovieVector, TasteProfile


def movie(tmdb_id: int, title: str, **fields) -> dict:
    return {
        "tmdb_id": tmdb_id,
        "title": title,
        "year": 2016,
        "genres": ["Drama"],
        "director": "Someone",
        "cast": ["A", "B"],
        "overview": f"The story of {title}.",
        "poster_path": None,
        "imdb_rating": None,
        "imdb_id": None,
        "runtime": None,
        "tmdb_score": None,
        "metacritic": None,
    } | fields


class FakeCatalog:
    """Answers catalog's GET /movies (by popularity, 2 per page) and GET /movies/{id}."""

    def __init__(self, movies: list[dict]):
        self.movies = movies  # most popular first
        self.down = False

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if self.down:
            raise httpx2.ConnectError("fake outage")
        path = request.url.path
        if path == "/movies":
            assert request.url.params["sort"] == "popular"
            page = int(request.url.params["page"])
            size = int(request.url.params["page_size"])
            items = self.movies[(page - 1) * size : page * size]
            body = {"items": items, "total": len(self.movies), "page": page, "page_size": size}
            return httpx2.Response(200, json=body)
        tmdb_id = int(path.removeprefix("/movies/"))
        found = [m for m in self.movies if m["tmdb_id"] == tmdb_id]
        return httpx2.Response(200, json=found[0]) if found else httpx2.Response(404)


@pytest.fixture
def catalog():
    return FakeCatalog([movie(1, "Arrival"), movie(2, "Her"), movie(3, "Moon")])


@pytest.fixture
def embed(engine, catalog, embedder):
    """Runs the job against the fake catalog and Bedrock."""

    def go(**options):
        client = CatalogClient("http://catalog", httpx2.MockTransport(catalog), page_size=2)
        return run(engine, client, embedder, workers=2, **options)

    return go


def stored(engine) -> dict[int, MovieVector]:
    with Session(engine) as session:
        return {v.tmdb_id: v for v in session.scalars(select(MovieVector))}


def test_movie_text_has_what_the_movie_is_about():
    text = movie_text(
        movie(
            329865,
            "Arrival",
            genres=["Drama", "Science Fiction"],
            director="Denis Villeneuve",
            cast=[
                "Amy Adams",
                "Jeremy Renner",
                "Forest Whitaker",
                "Michael Stuhlbarg",
                "Mark O",
                "Tzi Ma",
            ],
            overview="A linguist is recruited.",
        )
    )
    assert text == (
        "Released in 2016. Genres: Drama, Science Fiction. Directed by Denis Villeneuve. "
        "Starring: Amy Adams, Jeremy Renner, Forest Whitaker, Michael Stuhlbarg, Mark O. "
        "A linguist is recruited."
    )


def test_movie_text_leaves_out_the_title():
    # Titan matches on what title words mean: Arrival came out near Invasion and The Discovery.
    assert "Arrival" not in movie_text(movie(1, "Arrival", overview="A linguist is recruited."))


def test_movie_text_leaves_out_what_is_missing():
    text = movie_text(movie(1, "Nameless", genres=[], director=None, cast=[], overview=None))
    assert text == "Released in 2016."


def test_a_movie_with_nothing_else_is_described_by_its_title():
    text = movie_text(
        movie(1, "Nameless", year=None, genres=[], director=None, cast=[], overview=None)
    )
    assert text == "Nameless."


def test_every_movie_is_embedded_and_ranked_by_popularity(engine, embed, embedder):
    summary = embed()
    vectors = stored(engine)
    assert {m: v.popularity_rank for m, v in vectors.items()} == {1: 1, 2: 2, 3: 3}
    assert all(len(v.embedding) == DIMENSIONS and v.centered is not None for v in vectors.values())
    assert summary.embedded == 3
    assert len(embedder.calls) == 3


def test_a_second_run_only_embeds_what_changed(engine, embed, embedder, catalog):
    embed()
    embedder.calls.clear()
    catalog.movies[1] = movie(2, "Her", overview="A new overview.")
    catalog.movies.reverse()  # Popularity changed too.
    summary = embed()
    assert embedder.calls == [movie_text(catalog.movies[1])]
    assert summary.embedded == 1 and summary.unchanged == 2
    assert {m: v.popularity_rank for m, v in stored(engine).items()} == {3: 1, 2: 2, 1: 3}


def test_movies_gone_from_the_catalog_are_removed(engine, embed, catalog):
    embed()
    catalog.movies.pop()
    embed()
    assert set(stored(engine)) == {1, 2}


def test_a_bedrock_outage_keeps_what_was_done_and_the_next_run_continues(
    engine, embed, embedder, catalog
):
    catalog.movies += [movie(i, f"Movie {i}") for i in range(4, 11)]
    original = embedder.embed
    done = []

    def fail_after_four(text):
        if len(done) == 4:
            raise EmbeddingUnavailable("throttled")
        done.append(text)
        return original(text)

    embedder.embed = fail_after_four
    with pytest.raises(EmbeddingUnavailable):
        embed(batch_size=2)
    saved = stored(engine)
    assert 2 <= len(saved) <= 4  # Whole batches are saved; the failing batch is not.
    assert all(v.centered is not None for v in saved.values())

    embedder.embed = original
    embedder.calls.clear()
    summary = embed(batch_size=2)
    assert len(stored(engine)) == 10
    assert summary.unchanged == len(saved)
    assert len(embedder.calls) == 10 - len(saved)


def test_catalog_down_changes_nothing(engine, embed, catalog):
    catalog.down = True
    with pytest.raises(CatalogUnavailable):
        embed()
    assert stored(engine) == {}


def test_profiles_saved_before_the_embeddings_are_rebuilt_after(engine, embed, recompute):
    recompute(7, {1: 5, 2: 1})
    with Session(engine) as session:
        assert session.get(TasteProfile, 7).vector is None
    summary = embed()
    assert summary.profiles == 1
    with Session(engine) as session:
        assert session.get(TasteProfile, 7).vector is not None


def test_a_rating_made_while_profiles_are_rebuilt_is_kept(engine, embed, recompute, monkeypatch):
    recompute(7, {1: 5})
    recompute(8, {1: 5})
    original = profiles.recompute
    other_rated = []

    def rate_meanwhile(session, user_id, ratings, as_of):
        # While the job rebuilds the first profile, the other user rates a movie.
        if not other_rated:
            other_rated.append(15 - user_id)
            recompute(15 - user_id, {2: 4})
        original(session, user_id, ratings, as_of)

    monkeypatch.setattr(profiles, "recompute", rate_meanwhile)
    embed()
    with Session(engine) as session:
        assert session.get(TasteProfile, other_rated[0]).ratings == {"2": 4}


def bedrock_stub():
    client = boto3.client(
        "bedrock-runtime",
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    stubber = Stubber(client)
    return client, stubber


def test_bedrock_is_asked_for_normalized_vectors_of_the_right_size():
    client, stubber = bedrock_stub()
    payload = json.dumps({"embedding": [0.5] * DIMENSIONS, "inputTextTokenCount": 3}).encode()
    stubber.add_response(
        "invoke_model",
        {
            "body": StreamingBody(io.BytesIO(payload), len(payload)),
            "contentType": "application/json",
        },
        {
            "modelId": MODEL_ID,
            "contentType": "application/json",
            "accept": "application/json",
            "body": json.dumps(
                {"inputText": "Arrival.", "dimensions": DIMENSIONS, "normalize": True}
            ),
        },
    )
    with stubber:
        assert BedrockEmbedder(client).embed("Arrival.") == [0.5] * DIMENSIONS


@pytest.mark.parametrize(
    "code", ["ThrottlingException", "AccessDeniedException", "ValidationException"]
)
def test_bedrock_errors_stop_the_job(code):
    client, stubber = bedrock_stub()
    stubber.add_client_error("invoke_model", service_error_code=code, http_status_code=400)
    with stubber, pytest.raises(EmbeddingUnavailable, match=code):
        BedrockEmbedder(client).embed("Arrival.")


def test_a_missing_aws_profile_stops_the_job(monkeypatch, tmp_path):
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "credentials"))
    monkeypatch.setenv("AWS_PROFILE", "does-not-exist")
    with pytest.raises(EmbeddingUnavailable, match="does-not-exist"):
        BedrockEmbedder()


class Sent(Exception):
    """Stops a request before it leaves, keeping its Authorization header."""


def authorization_sent(monkeypatch, **env) -> str:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    embedder = BedrockEmbedder()

    def capture(request, **_):
        raise Sent(request.headers["Authorization"].decode())

    embedder._client.meta.events.register("before-send", capture)
    with pytest.raises(Sent) as sent:
        embedder.embed("Arrival.")
    return str(sent.value)


def test_a_bedrock_api_key_is_sent_as_a_bearer_token(monkeypatch):
    header = authorization_sent(monkeypatch, AWS_BEARER_TOKEN_BEDROCK="test-api-key")
    assert header == "Bearer test-api-key"


def test_without_an_api_key_the_aws_profile_signs_the_request(monkeypatch):
    # Compose passes the variable empty when .env has no key.
    header = authorization_sent(monkeypatch, AWS_BEARER_TOKEN_BEDROCK="")
    assert header.startswith("AWS4-HMAC-SHA256")


def test_an_empty_aws_profile_means_the_default_one(monkeypatch):
    header = authorization_sent(monkeypatch, AWS_PROFILE="", AWS_BEARER_TOKEN_BEDROCK="k")
    assert header == "Bearer k"


def test_the_test_stacks_embedder_puts_alike_texts_close():
    embedder = WordsEmbedder()
    comedy = embedder.embed("Genres: Comedy, Romance. Directed by Nora Ephron.")
    also_comedy = embedder.embed("Genres: Comedy. Directed by Nora Ephron.")
    horror = embedder.embed("Genres: Horror. Directed by Wes Craven.")

    def cosine(a, b):
        return sum(x * y for x, y in zip(a, b, strict=True))

    assert len(comedy) == DIMENSIONS
    assert embedder.embed("Genres: Horror. Directed by Wes Craven.") == horror
    assert cosine(comedy, also_comedy) > cosine(comedy, horror)
