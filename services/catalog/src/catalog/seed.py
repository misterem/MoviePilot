"""Fills the catalog with popular movies that are in both TMDB and MovieLens.

Safe to run again: it skips movies fetched recently, so it continues where it stopped, and
refreshes the others. Run it with: docker compose run --rm seed
"""

import argparse
import csv
import io
import os
import re
import sys
import zipfile
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from itertools import batched
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, Select, case, or_, select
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
# TMDB writes "xx" for "No Language".
LANGUAGE_CODE = re.compile(r"[a-z]{2}")
NO_LANGUAGE = "xx"
# From OMDB, for the IMDb id: cleared when TMDB corrects the id.
OMDB_COLUMNS = [
    Movie.imdb_rating,
    Movie.metacritic,
    Movie.imdb_languages,
    Movie.main_language,
    Movie.omdb_attempted_at,
    Movie.omdb_fetched_at,
]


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


def names(items: list[dict[str, Any]] | None) -> list[str]:
    return [item["name"] for item in items or [] if item.get("name")]


def language_codes(languages: Any) -> list[str]:
    if not isinstance(languages, list):
        return []
    codes = [item.get("iso_639_1") for item in languages if isinstance(item, dict)]
    usable = [
        code
        for code in codes
        if isinstance(code, str) and LANGUAGE_CODE.fullmatch(code) and code != NO_LANGUAGE
    ]
    return list(dict.fromkeys(usable))


def to_row(movie: dict[str, Any], now: datetime) -> dict[str, Any] | None:
    """TMDB leaves fields out or empty. Only the id and the title are required."""
    title = movie.get("title")
    if not title or not movie.get("id"):
        return None
    credits = movie.get("credits") or {}
    crew = [person for person in credits.get("crew") or [] if person.get("job") == "Director"]
    votes = movie.get("vote_count") or 0
    release_date = movie.get("release_date") or ""
    return {
        "tmdb_id": movie["id"],
        "imdb_id": movie.get("imdb_id") or None,
        "title": title,
        "search_text": normalize(f"{title} {movie.get('original_title') or ''}"),
        "year": int(release_date[:4]) if release_date[:4].isdigit() else None,
        "runtime": movie.get("runtime") or None,
        "genres": names(movie.get("genres")),
        "director": ", ".join(names(crew)) or None,
        "cast": names(credits.get("cast"))[:CAST_SIZE],
        "overview": movie.get("overview") or None,
        "poster_path": movie.get("poster_path") or None,
        "original_language": movie.get("original_language") or None,
        "spoken_languages": language_codes(movie.get("spoken_languages")),
        "tmdb_score": movie.get("vote_average") if votes else None,
        "tmdb_votes": votes,
        "tmdb_fetched_at": now,
    }


def save(session: Session, rows: list[dict[str, Any]]) -> None:
    """A refresh keeps the OMDB scores, unless TMDB corrected the IMDb id they belong to."""
    if not rows:
        return
    statement = insert(Movie).values(rows)
    updates = {name: statement.excluded[name] for name in rows[0] if name != "tmdb_id"}
    same_id = Movie.imdb_id.is_not_distinct_from(statement.excluded.imdb_id)
    for column in OMDB_COLUMNS:
        updates[column.key] = case((same_id, column), else_=None)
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
        fetched = dict(session.execute(select(Movie.tmdb_id, Movie.tmdb_fetched_at)).all())
        # Stored before the languages were kept: fetched again, however recently.
        no_language = set(session.scalars(no_language_ids()))
        # Stored movies that are no longer among the most popular stay, so they are refreshed too.
        waiting = [
            tmdb_id
            for tmdb_id in dict.fromkeys([*ids, *fetched])
            if tmdb_id not in fetched
            or fetched[tmdb_id] <= now - REFRESH_AFTER
            or tmdb_id in no_language
        ]
        print(f"{len(ids)} movies chosen, {len(waiting)} to fetch")
        fetch_and_save(session, client, waiting, pool, now)


def fill_languages(engine: Engine, client: TmdbClient, now: datetime) -> None:
    """Fetches again only the stored movies with no original or no spoken languages: what
    production needs once after each was added, without the MovieLens file. Safe to run again."""
    with Session(engine) as session, ThreadPoolExecutor(WORKERS) as pool:
        waiting = list(session.scalars(no_language_ids()))
        print(f"{len(waiting)} movies without languages to fetch")
        fetch_and_save(session, client, waiting, pool, now)


def no_language_ids() -> Select[tuple[int]]:
    missing = or_(Movie.original_language.is_(None), Movie.spoken_languages.is_(None))
    return select(Movie.tmdb_id).where(missing).order_by(Movie.tmdb_id)


def fetch_and_save(
    session: Session,
    client: TmdbClient,
    waiting: list[int],
    pool: ThreadPoolExecutor,
    now: datetime,
) -> None:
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
