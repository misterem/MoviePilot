"""Trains recommender v2 on MovieLens 32M and compares it with v1 on MovieLens users it never saw.

Run it with `docker compose run --rm train` (after the embed job: v1 needs the movie vectors).
It saves the model file only if v2 beats v1 on the test users:
- lower RMSE than v1 "predicted" (how far predicted stars are from the real ones), and
- higher precision@10 than both v1 methods (of the 10 best movies, how many the user liked).

Holdout: MovieLens users are split 80 % training, 10 % validation (to choose the settings:
`--split validation`, never saves) and 10 % test. Each held-out user with at least HOLDOUT_MIN
catalog ratings is a new user: their earliest ratings are folded in, rounded to whole stars as
our users give them, and the later ones are predicted. Two cases: the earliest half, and only
the first 10 (our minimum for a list). The rule uses the first.
"""

import argparse
import csv
import io
import json
import logging
import sys
import time
import zipfile
from array import array
from collections.abc import Iterator
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

import numpy as np
from sqlalchemy.orm import Session

from moviepilot_common import Settings, make_engine

from .mf import Model, save_model, train
from .profiles import score_catalog
from .vectors import catalog_vectors

logger = logging.getLogger(__name__)

# Held-out users need this many catalog ratings: half to fold in, half to predict.
HOLDOUT_MIN = 20
# The second case: only as many folded in as a list needs.
FIRST = 10
LIKED = 4  # Stars from which a later rating counts as a hit for precision@10.
TOP = 10
PARTS = {"train": 0.8, "validation": 0.1, "test": 0.1}


class Ratings(NamedTuple):
    """MovieLens ratings of catalog movies, one entry per (user, movie)."""

    users: np.ndarray  # MovieLens user ids
    movies: np.ndarray  # TMDB ids
    stars: np.ndarray  # 0.5 to 5
    times: np.ndarray  # Unix seconds


class Case(NamedTuple):
    folded: dict[int, int]  # tmdb_id: whole stars, as our users give them
    later: dict[int, float]  # tmdb_id: MovieLens stars, to predict


def read_movielens(archive: str | Path, catalog: set[int]) -> Ratings:
    """The ratings of catalog movies, read straight from the MovieLens zip. MovieLens ids are
    mapped to TMDB ids with links.csv; if a user rated one TMDB movie twice (two MovieLens ids),
    the later rating is kept."""
    with zipfile.ZipFile(archive) as files:
        names = {Path(name).name: name for name in files.namelist()}
        with files.open(names["links.csv"]) as raw:
            to_tmdb = {
                int(row["movieId"]): int(row["tmdbId"])
                for row in csv.DictReader(io.TextIOWrapper(raw, "utf-8"))
                if row["tmdbId"] and int(row["tmdbId"]) in catalog
            }
        users, movies, stars, times = array("q"), array("q"), array("f"), array("q")
        with files.open(names["ratings.csv"]) as raw:
            reader = csv.reader(io.TextIOWrapper(raw, "utf-8"))
            next(reader)  # userId,movieId,rating,timestamp
            for user, movie, rating, timestamp in reader:
                tmdb_id = to_tmdb.get(int(movie))
                if tmdb_id is not None:
                    users.append(int(user))
                    movies.append(tmdb_id)
                    stars.append(float(rating))
                    times.append(int(timestamp))
    ratings = Ratings(*(np.frombuffer(a, dtype=a.typecode) for a in (users, movies, stars, times)))
    # Sorted by user, then time; of two ratings of one movie the last is kept.
    order = np.lexsort((ratings.times, ratings.users))
    ratings = Ratings(*(column[order] for column in ratings))
    pair = ratings.users * (1 << 32) + ratings.movies
    _, last = np.unique(pair[::-1], return_index=True)
    keep = np.sort(len(pair) - 1 - last)
    return Ratings(*(column[keep] for column in ratings))


def split_users(users: np.ndarray, seed: int = 0) -> dict[str, np.ndarray]:
    """Every user goes to one part, at random but the same each run."""
    unique = np.unique(users)
    shuffled = np.random.default_rng(seed).permutation(unique)
    parts, start = {}, 0
    for name, share in PARTS.items():
        end = len(unique) if name == list(PARTS)[-1] else start + round(share * len(unique))
        parts[name] = np.sort(shuffled[start:end])
        start = end
    return parts


def whole_stars(stars: np.ndarray) -> np.ndarray:
    """MovieLens half stars as our 1-5 whole stars: halves round up, 0.5 becomes 1."""
    return np.clip(np.floor(stars + 0.5), 1, 5).astype(int)


def holdout_cases(ratings: Ratings, users: np.ndarray, first: int | None = None) -> Iterator[Case]:
    """A case per user in `users` with at least HOLDOUT_MIN ratings: the earliest half folded in
    (or the earliest `first`), the rest to predict. `ratings` is sorted by user, then time."""
    chosen = np.isin(ratings.users, users)
    users_, movies, stars = ratings.users[chosen], ratings.movies[chosen], ratings.stars[chosen]
    starts = np.flatnonzero(np.r_[True, users_[1:] != users_[:-1], True])
    for start, end in zip(starts[:-1], starts[1:], strict=True):
        if end - start < HOLDOUT_MIN:
            continue
        cut = start + (first if first is not None else (end - start) // 2)
        folded = dict(
            zip(movies[start:cut].tolist(), whole_stars(stars[start:cut]).tolist(), strict=True)
        )
        later = dict(zip(movies[cut:end].tolist(), stars[cut:end].tolist(), strict=True))
        yield Case(folded, later)


def compare(
    model: Model,
    ids: np.ndarray,
    vectors: np.ndarray,
    cases: Iterator[Case],
    popularity: np.ndarray,
) -> dict:
    """RMSE and precision@10 of every method, scored the way the service scores them, plus two
    baselines: the user's average stars (RMSE) and the most rated movies (precision@10)."""
    errors: dict[str, list[float]] = {"collaborative": [], "predicted": [], "average": []}
    hits: dict[str, list[float]] = {
        "collaborative": [],
        "predicted": [],
        "similarity": [],
        "popular": [],
    }
    popular_ranks = np.empty(len(ids), dtype=int)
    popular_ranks[np.argsort(-popularity, kind="stable")] = np.arange(len(ids))
    users = skipped = 0
    for case in cases:
        profile, lists = score_catalog(ids, vectors, case.folded, model)
        later_rows = np.flatnonzero(np.isin(ids, list(case.later)))
        if profile is None or len(later_rows) == 0:
            skipped += 1
            continue
        users += 1
        truth = np.array([case.later[int(ids[row])] for row in later_rows])
        for method in ("collaborative", "predicted"):
            errors[method].extend((lists[method][0][later_rows] - truth).tolist())
        errors["average"].extend((np.mean(list(case.folded.values())) - truth).tolist())
        liked = set(ids[later_rows[truth >= LIKED]].tolist())
        candidates = ~np.isin(ids, list(case.folded))
        rankings = {method: ranks for method, (_, ranks) in lists.items()}
        rankings["popular"] = popular_ranks
        for method, ranks in rankings.items():
            rows = np.flatnonzero(candidates)
            best = rows[np.argsort(ranks[rows], kind="stable")[:TOP]]
            hits[method].append(len(liked & set(ids[best].tolist())) / TOP)
    report: dict = {"users": users, "skipped": skipped}
    for method in ("collaborative", "predicted", "similarity", "average", "popular"):
        report[method] = {
            "rmse": _rmse(errors[method]) if method in errors else None,
            "precision_at_10": float(np.mean(hits[method])) if method in hits else None,
        }
    return report


def _rmse(errors: list[float]) -> float | None:
    return float(np.sqrt(np.mean(np.square(errors)))) if errors else None


def beats_v1(report: dict) -> bool:
    """The rule: lower RMSE than v1 "predicted" and higher precision@10 than both v1 methods."""
    v2, predicted, similarity = (report[m] for m in ("collaborative", "predicted", "similarity"))
    return v2["rmse"] < predicted["rmse"] and v2["precision_at_10"] > max(
        predicted["precision_at_10"], similarity["precision_at_10"]
    )


def run(
    session: Session,
    archive: str | Path,
    out: str | Path,
    *,
    factors: int,
    regularization: float,
    iterations: int,
    split: str = "test",
    seed: int = 0,
) -> dict:
    """Trains, compares, and saves the model to `out` if the split is "test" and v2 wins."""
    started = time.monotonic()
    ids, vectors = catalog_vectors(session)
    if len(ids) == 0:
        raise SystemExit("No movie vectors: run the embed job first (v1 is compared against them).")
    ratings = read_movielens(archive, set(ids.tolist()))
    logger.info(
        "%d ratings of %d catalog movies by %d users (%.0f s)",
        len(ratings.stars),
        len(np.unique(ratings.movies)),
        len(np.unique(ratings.users)),
        time.monotonic() - started,
    )
    parts = split_users(ratings.users, seed)
    training = np.isin(ratings.users, parts["train"])
    tmdb_ids = np.unique(ratings.movies[training])
    _, users = np.unique(ratings.users[training], return_inverse=True)
    model = train(
        users,
        np.searchsorted(tmdb_ids, ratings.movies[training]),
        ratings.stars[training],
        tmdb_ids=tmdb_ids,
        factors=factors,
        regularization=regularization,
        iterations=iterations,
        seed=seed,
    )
    version = f"v2-mf-{datetime.now(UTC):%Y%m%d}-{sha256(model.factors.tobytes()).hexdigest()[:8]}"
    model = model._replace(version=version)
    logger.info("trained %s (%.0f s)", version, time.monotonic() - started)

    popularity = np.zeros(len(ids))
    known = np.isin(ids, tmdb_ids)
    popularity[known] = model.rating_counts[np.searchsorted(tmdb_ids, ids[known])]
    report = {
        "split": split,
        "settings": {
            "factors": factors,
            "regularization": regularization,
            "iterations": iterations,
        },
        "half": compare(model, ids, vectors, holdout_cases(ratings, parts[split]), popularity),
        f"first_{FIRST}": compare(
            model, ids, vectors, holdout_cases(ratings, parts[split], FIRST), popularity
        ),
    }
    report["beats_v1"] = beats_v1(report["half"])
    logger.info("compared on %s users (%.0f s)", split, time.monotonic() - started)
    if split == "test" and report["beats_v1"]:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        save_model(out, model, report)
        logger.info("v2 beats v1: saved %s to %s", version, out)
    elif split == "test":
        logger.warning("v2 does not beat v1: no model saved")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("archive", help="MovieLens 32M zip")
    parser.add_argument("--out", default="/models/collaborative.npz")
    parser.add_argument("--factors", type=int, default=64)
    parser.add_argument("--regularization", type=float, default=0.05)
    parser.add_argument("--iterations", type=int, default=15)
    parser.add_argument("--split", choices=["validation", "test"], default="test")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    engine = make_engine(Settings().database_url)
    try:
        with Session(engine) as session:
            report = run(
                session,
                args.archive,
                args.out,
                factors=args.factors,
                regularization=args.regularization,
                iterations=args.iterations,
                split=args.split,
            )
    finally:
        engine.dispose()
    print(json.dumps(report, indent=2))
    return 0 if args.split == "validation" or report["beats_v1"] else 1


if __name__ == "__main__":
    sys.exit(main())
