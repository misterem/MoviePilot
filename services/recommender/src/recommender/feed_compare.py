"""Compares rate feeds by playing onboarding for MovieLens users the v2 model never saw.

Run it with `docker compose run --rm train python -m recommender.feed_compare /data/ml-32m.zip`
(after the train job saved a model). Each user is asked FEED_SIZE movies at a time, as on the
Rate page: a movie they rated in MovieLens is answered with their stars (rounded to whole stars),
any other with "haven't seen". It stops at RATINGS_FOR_A_LIST ratings, or after MAX_ASKED movies.
Reported per feed: how many movies were asked, and how well each method then predicts the
user's other ratings (the same measures as the train job).
"""

import argparse
import json
import logging
import sys

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from moviepilot_common import Settings, make_engine

from .mf import Model, load_model, pick_liked
from .models import MovieVector
from .recommendations import POOL_SIZE
from .taste import pick_to_rate
from .train import HOLDOUT_MIN, Case, Ratings, compare, read_movielens, split_users, whole_stars
from .vectors import catalog_vectors

logger = logging.getLogger(__name__)

FEED_SIZE = 5  # The Rate page asks this many at a time.
RATINGS_FOR_A_LIST = 10
MAX_ASKED = 300


def onboard(
    seen: dict[int, float],
    order: np.ndarray,
    vectors: dict[int, np.ndarray],
    model: Model | None,
    weight: float,
) -> tuple[dict[int, int], int]:
    """The ratings a user with MovieLens ratings `seen` gives during onboarding, and how many
    movies they were asked. `order`: catalog movies, most popular first. `model` None: the v1
    feed (unlike the movies answered); else the v2 feed (the highest predicted stars), with
    this weight."""
    answered: list[int] = []
    rated: dict[int, int] = {}
    while len(rated) < RATINGS_FOR_A_LIST and len(answered) < MAX_ASKED:
        taken = set(answered)
        candidates = np.array([m for m in order if m not in taken][:POOL_SIZE], dtype=np.int64)
        if len(candidates) == 0:
            break
        picks = None
        if model is not None:
            picks = pick_liked(model, rated, candidates, FEED_SIZE, weight)
        if picks is None:
            matrix = np.stack([vectors[m] for m in candidates])
            done = np.stack([vectors[m] for m in answered]) if answered else np.empty((0, 0))
            picks = pick_to_rate(matrix, done, FEED_SIZE)
        for index in picks:
            movie = int(candidates[index])
            answered.append(movie)
            if movie in seen:
                rated[movie] = int(whole_stars(np.array([seen[movie]]))[0])
    return rated, len(answered)


def run(
    session: Session,
    archive: str,
    model: Model,
    *,
    weights: list[float | None],
    split: str,
    users: int,
    seed: int = 0,
) -> dict:
    ids, matrix = catalog_vectors(session)
    vectors = {int(m): matrix[i] for i, m in enumerate(ids)}
    order = np.array(
        session.scalars(
            select(MovieVector.tmdb_id)
            .where(MovieVector.centered.is_not(None))
            .order_by(MovieVector.popularity_rank, MovieVector.tmdb_id)
        ).all(),
        dtype=np.int64,
    )
    ratings = read_movielens(archive, set(ids.tolist()))
    chosen = _users(ratings, split_users(ratings.users, seed)[split], users, seed)
    popularity = np.zeros(len(ids))
    known = np.isin(ids, model.tmdb_ids)
    popularity[known] = model.rating_counts[np.searchsorted(model.tmdb_ids, ids[known])]
    # A weight of None is the v1 feed.
    variants = {("v1" if w is None else f"v2 weight {w:g}"): w for w in weights}
    report: dict = {"split": split, "users": len(chosen)}
    for name, weight in variants.items():
        cases, asked = [], []
        feed_model = None if weight is None else model
        for seen in chosen:
            rated, count = onboard(seen, order, vectors, feed_model, weight or 0.0)
            asked.append(count)
            later = {m: s for m, s in seen.items() if m not in rated}
            if len(rated) >= RATINGS_FOR_A_LIST and later:
                cases.append(Case(rated, later))
        result = compare(model, ids, matrix, iter(cases), popularity)
        report[name] = {
            "asked_mean": float(np.mean(asked)),
            "asked_median": float(np.median(asked)),
            "reached_a_list": len(cases),
            "collaborative": result["collaborative"],
            "predicted": result["predicted"],
            "similarity": result["similarity"],
        }
        logger.info("%s: %s", name, json.dumps(report[name]))
    return report


def _users(ratings: Ratings, part: np.ndarray, count: int, seed: int) -> list[dict[int, float]]:
    """Up to `count` users of `part` with at least HOLDOUT_MIN catalog ratings, at random."""
    chosen = np.isin(ratings.users, part)
    users, movies, stars = ratings.users[chosen], ratings.movies[chosen], ratings.stars[chosen]
    starts = np.flatnonzero(np.r_[True, users[1:] != users[:-1], True])
    spans = [(a, b) for a, b in zip(starts[:-1], starts[1:], strict=True) if b - a >= HOLDOUT_MIN]
    rng = np.random.default_rng(seed)
    picked = rng.permutation(len(spans))[:count]
    return [
        dict(zip(movies[a:b].tolist(), stars[a:b].tolist(), strict=True))
        for a, b in (spans[i] for i in sorted(picked))
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("archive", help="MovieLens 32M zip")
    parser.add_argument("--model", default="/models/collaborative.npz")
    parser.add_argument("--weights", type=float, nargs="+", default=[1], help="v2 feeds to try")
    parser.add_argument("--no-v1", action="store_true", help="skip the v1 feed (the slow one)")
    parser.add_argument("--split", choices=["validation", "test"], default="validation")
    parser.add_argument("--users", type=int, default=2000)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    model = load_model(args.model)
    if model is None:
        raise SystemExit(f"No model at {args.model}: run the train job first.")
    engine = make_engine(Settings().database_url)
    try:
        with Session(engine) as session:
            report = run(
                session,
                args.archive,
                model,
                weights=([] if args.no_v1 else [None]) + args.weights,
                split=args.split,
                users=args.users,
            )
    finally:
        engine.dispose()
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
