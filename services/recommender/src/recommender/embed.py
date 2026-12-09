"""The embed job: one Titan embedding per catalog movie, stored in movie_vectors.

Run it with `docker compose run --rm embed`. It reads movies from catalog's API and calls
Bedrock only for movies that are new or whose text changed, saving every batch. If it stops
(Bedrock down, throttled, Ctrl+C), run it again: it continues where it stopped.
At the end it centers all vectors and rebuilds every user's profile.
"""

import hashlib
import json
import logging
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Protocol

import boto3
import httpx2
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import Field
from sqlalchemy import Engine, delete, select, update
from sqlalchemy.orm import Session

from moviepilot_common import Settings, make_engine

from .models import DIMENSIONS, MovieVector
from .profiles import recompute_all
from .vectors import recenter, save_embedding

logger = logging.getLogger(__name__)

MODEL_ID = "amazon.titan-embed-text-v2:0"
STARRING = 5  # The first cast members are the leads.


class CatalogUnavailable(Exception):
    pass


class EmbeddingUnavailable(Exception):
    pass


class Embedder(Protocol):
    def embed(self, text: str) -> list[float]: ...


@dataclass
class Summary:
    embedded: int = 0
    unchanged: int = 0
    removed: int = 0
    profiles: int = 0


def movie_text(movie: dict) -> str:
    """What the embedding describes: year, genres, director, leads and the plot.

    The title is left out: Titan matches on what its words mean, so Arrival came out closest to
    Invasion and The Discovery. Sequels still match through their plot, director and cast."""
    parts = []
    if movie.get("year"):
        parts.append(f"Released in {movie['year']}")
    if movie.get("genres"):
        parts.append(f"Genres: {', '.join(movie['genres'])}")
    if movie.get("director"):
        parts.append(f"Directed by {movie['director']}")
    if movie.get("cast"):
        parts.append(f"Starring: {', '.join(movie['cast'][:STARRING])}")
    overview = (movie.get("overview") or "").strip()
    if not parts and not overview:  # Bedrock refuses an empty text.
        parts = [movie["title"]]
    text = ". ".join(parts) + "." if parts else ""
    return f"{text} {overview}".strip()


def text_hash(text: str) -> str:
    """Changes when the text or the model does, so either makes the movie embed again."""
    return hashlib.sha256(f"{MODEL_ID}:{DIMENSIONS}\n{text}".encode()).hexdigest()


class CatalogClient:
    def __init__(
        self, base_url: str, transport: httpx2.BaseTransport | None = None, page_size: int = 100
    ):
        self._client = httpx2.Client(base_url=base_url, timeout=10, transport=transport)
        self.page_size = page_size

    def ids_by_popularity(self) -> list[int]:
        ids: list[int] = []
        page = 1
        while True:
            body = self._get(
                "/movies", {"sort": "popular", "page": page, "page_size": self.page_size}
            )
            ids += [item["tmdb_id"] for item in body["items"]]
            if not body["items"] or len(ids) >= body["total"]:
                return ids
            page += 1

    def movie(self, tmdb_id: int) -> dict:
        return self._get(f"/movies/{tmdb_id}")

    def _get(self, path: str, params: dict | None = None) -> dict:
        try:
            response = self._client.get(path, params=params)
            response.raise_for_status()
            return response.json()
        except (httpx2.HTTPError, ValueError) as error:
            raise CatalogUnavailable(f"catalog {path}: {error}") from error


class BedrockEmbedder:
    """Titan Text Embeddings V2 through Bedrock, in AWS_REGION. Signs in with a Bedrock API key
    (AWS_BEARER_TOKEN_BEDROCK) if one is set, otherwise with the AWS_PROFILE in ~/.aws."""

    def __init__(self, client=None):
        # Compose passes these empty when .env leaves them out. botocore would take an empty key
        # as a key, and an empty profile name as a profile, so unset them.
        for name in ("AWS_BEARER_TOKEN_BEDROCK", "AWS_PROFILE"):
            if os.environ.get(name) == "":
                del os.environ[name]
        # Adaptive retries slow down when Bedrock throttles, then give up.
        config = Config(
            retries={"mode": "adaptive", "total_max_attempts": 6},
            connect_timeout=5,
            read_timeout=30,
        )
        try:
            # Passed on, since not every botocore reads AWS_REGION (None: the profile's region).
            region = os.environ.get("AWS_REGION") or None
            self._client = client or boto3.client(
                "bedrock-runtime", region_name=region, config=config
            )
        except BotoCoreError as error:  # e.g. AWS_PROFILE names no profile in ~/.aws
            raise EmbeddingUnavailable(str(error)) from error

    def embed(self, text: str) -> list[float]:
        body = {"inputText": text, "dimensions": DIMENSIONS, "normalize": True}
        try:
            response = self._client.invoke_model(
                modelId=MODEL_ID,
                contentType="application/json",
                accept="application/json",
                body=json.dumps(body),
            )
            return json.loads(response["body"].read())["embedding"]
        except (ClientError, BotoCoreError) as error:
            raise EmbeddingUnavailable(str(error)) from error


def run(
    engine: Engine,
    catalog: CatalogClient,
    embedder: Embedder,
    workers: int = 4,
    batch_size: int = 50,
) -> Summary:
    summary = Summary()
    ids = catalog.ids_by_popularity()
    if not ids:  # Would otherwise remove every vector.
        raise CatalogUnavailable("the catalog has no movies; run the seed first")
    rank = {tmdb_id: position for position, tmdb_id in enumerate(ids, start=1)}
    with Session(engine) as session:
        known = dict(session.execute(select(MovieVector.tmdb_id, MovieVector.text_hash)).all())
        # Popularity changes between seed runs; it costs nothing to update.
        ranks = [{"tmdb_id": m, "popularity_rank": rank[m]} for m in known if m in rank]
        if ranks:
            session.execute(update(MovieVector), ranks)
        session.commit()

        def prepare(tmdb_id: int) -> tuple[int, str, str]:
            text = movie_text(catalog.movie(tmdb_id))
            return tmdb_id, text, text_hash(text)

        def embed(item: tuple[int, str, str]) -> tuple[int, str, list[float]]:
            tmdb_id, text, hashed = item
            return tmdb_id, hashed, embedder.embed(text)

        try:
            with ThreadPoolExecutor(workers) as pool:
                for start in range(0, len(ids), batch_size):
                    prepared = list(pool.map(prepare, ids[start : start + batch_size]))
                    todo = [item for item in prepared if known.get(item[0]) != item[2]]
                    summary.unchanged += len(prepared) - len(todo)
                    for tmdb_id, hashed, vector in pool.map(embed, todo):
                        save_embedding(session, tmdb_id, rank[tmdb_id], hashed, vector)
                    session.commit()
                    summary.embedded += len(todo)
                    logger.info("%d of %d movies done", start + len(prepared), len(ids))
            gone = delete(MovieVector).where(MovieVector.tmdb_id.not_in(ids))
            summary.removed = session.execute(gone).rowcount
            session.commit()
        finally:
            # Also after a failure, so the movies saved so far can be used.
            session.rollback()
            recenter(session)
            session.commit()
            summary.profiles = recompute_all(session)
    return summary


class WordsEmbedder:
    """For the end-to-end test stack only (E2E_FAKES): no Bedrock. Each word of the text adds
    to one of the numbers, chosen by its hash, so movies sharing genres, director or cast are
    alike. The same text always gives the same vector."""

    def embed(self, text: str) -> list[float]:
        vector = [0.0] * DIMENSIONS
        for word in text.lower().replace(",", " ").replace(".", " ").split():
            slot = int.from_bytes(hashlib.sha256(word.encode()).digest()[:4], "big")
            vector[slot % DIMENSIONS] += 1.0
        norm = sum(v * v for v in vector) ** 0.5 or 1.0
        return [v / norm for v in vector]


class EmbedSettings(Settings):
    catalog_url: str = Field(default="http://catalog:8000")
    e2e_fakes: bool = False


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx2").setLevel(logging.WARNING)  # One line per catalog request.
    settings = EmbedSettings()
    engine = make_engine(settings.database_url)
    try:
        embedder = WordsEmbedder() if settings.e2e_fakes else BedrockEmbedder()
        summary = run(engine, CatalogClient(settings.catalog_url), embedder)
    except (CatalogUnavailable, EmbeddingUnavailable) as error:
        logger.error("Stopped: %s. What was saved is kept; run the job again to continue.", error)
        return 1
    finally:
        engine.dispose()
    logger.info(
        "Done: %d embedded, %d unchanged, %d removed, %d profiles rebuilt.",
        summary.embedded,
        summary.unchanged,
        summary.removed,
        summary.profiles,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
