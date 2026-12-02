"""Fills the catalog with popular movies that are in both TMDB and MovieLens.

Safe to run again: it skips movies fetched recently, so it continues where it stopped, and
refreshes the others. Run it with: docker compose run --rm seed
"""

import argparse
import csv
import io
import os
import sys
import zipfile
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from itertools import batched
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from moviepilot_common import Settings, make_engine

from .models import Movie
from .search import normalize
from .tmdb import TmdbClient, TmdbError, TmdbNotFound

SIZE = 5000
# TMDB allows keeping its data for at most 6 months.
REFRESH_AFTER = timedelta(days=30)
BATCH = 50
WORKERS = 8
CAST_SIZE = 10


def read_movielens_ids(archive: Path) -> set[int]:
    with zipfile.ZipFile(archive) as files:
        name = next((n for n in files.namelist() if n.endswith("/links.csv")), None)
        if name is None:
            raise ValueError(f"{archive} has no links.csv")
        with files.open(name) as raw:
            rows = csv.DictReader(io.TextIOWrapper(raw, "utf-8"))
            return {int(row["tmdbId"]) for row in rows if row["tmdbId"]}


def choose_ids(popular: Iterable[int], movielens: set[int], size: int) -> list[int]:
    # TMDB's order can shift while we page through it, which repeats a movie.
    chosen: dict[int, None] = {}
    for tmdb_id in popular:
        if tmdb_id in movielens:
            chosen[tmdb_id] = None
        if len(chosen) == size:
            break
    return list(chosen)


def to_row(movie: dict[str, Any], now: datetime) -> dict[str, Any] | None:
    """TMDB leaves fields out or empty. Only the id and the title are required."""
    title = movie.get("title")
    if not title or not movie.get("id"):
        return None
    credits = movie.get("credits") or {}
    directors = [c["name"] for c in credits.get("crew") or [] if c.get("job") == "Director"]
    votes = movie.get("vote_count") or 0
    release_date = movie.get("release_date") or ""
    return {
        "tmdb_id": movie["id"],
        "imdb_id": movie.get("imdb_id") or None,
        "title": title,
        "search_text": normalize(f"{title} {movie.get('original_title') or ''}"),
        "year": int(release_date[:4]) if release_date[:4].isdigit() else None,
        "runtime": movie.get("runtime") or None,
        "genres": [genre["name"] for genre in movie.get("genres") or []],
        "director": ", ".join(directors) or None,
        "cast": [person["name"] for person in (credits.get("cast") or [])[:CAST_SIZE]],
        "overview": movie.get("overview") or None,
        "poster_path": movie.get("poster_path") or None,
        "tmdb_score": movie.get("vote_average") if votes else None,
        "tmdb_votes": votes,
        "tmdb_fetched_at": now,
    }


def save(session: Session, rows: list[dict[str, Any]]) -> None:
    """OMDB scores are not in the rows, so a refresh keeps them."""
    if not rows:
        return
    statement = insert(Movie).values(rows)
    updates = {name: statement.excluded[name] for name in rows[0] if name != "tmdb_id"}
    session.execute(statement.on_conflict_do_update(index_elements=["tmdb_id"], set_=updates))
    session.commit()


def fetch_rows(
    client: TmdbClient, ids: Iterable[int], pool: ThreadPoolExecutor, now: datetime
) -> Iterator[dict[str, Any] | None]:
    def fetch(tmdb_id: int) -> dict[str, Any] | None:
        try:
            return to_row(client.movie(tmdb_id), now)
        except TmdbNotFound:
            return None

    return pool.map(fetch, ids)


def seed(engine: Engine, client: TmdbClient, movielens: set[int], size: int, now: datetime) -> None:
    ids = choose_ids(client.most_voted_ids(), movielens, size)
    with Session(engine) as session, ThreadPoolExecutor(WORKERS) as pool:
        fresh = set(
            session.scalars(
                select(Movie.tmdb_id).where(Movie.tmdb_fetched_at > now - REFRESH_AFTER)
            )
        )
        waiting = [tmdb_id for tmdb_id in ids if tmdb_id not in fresh]
        print(f"{len(ids)} movies chosen, {len(waiting)} to fetch")
        saved = 0
        # Saved batch by batch: if TMDB fails, the next run continues from here.
        for batch in batched(waiting, BATCH, strict=False):
            rows = [row for row in fetch_rows(client, batch, pool, now) if row]
            save(session, rows)
            saved += len(rows)
            print(f"{saved} saved", flush=True)
        print(f"Done. {len(waiting) - saved} skipped because TMDB has no usable data for them")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="the MovieLens 32M zip file")
    parser.add_argument("--size", type=int, default=SIZE)
    arguments = parser.parse_args()
    api_key = os.environ.get("TMDB_API_KEY")
    if not api_key:
        print("Set TMDB_API_KEY in .env", file=sys.stderr)
        return 1
    if not arguments.archive.is_file():
        print(f"{arguments.archive} not found; see the README", file=sys.stderr)
        return 1
    engine = make_engine(Settings().database_url)
    try:
        seed(
            engine,
            TmdbClient(api_key),
            read_movielens_ids(arguments.archive),
            arguments.size,
            datetime.now(UTC),
        )
    except TmdbError as error:
        print(f"Stopped: {error}. Run it again to continue.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
