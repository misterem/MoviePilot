"""The math of recommender v2: matrix factorization, kept apart from the database so it can be
tested on its own.

A rating is explained as: average + user bias + movie bias + user factors · movie factors. The
factors are a few numbers per user and per movie, learned from MovieLens so that alike users and
alike movies get alike numbers. Training alternates: with the movie factors fixed, each user's
best factors and bias are one small least-squares problem (`ridge`); then the same for each movie
with the user factors fixed (alternating least squares, ALS). A new user is "folded in" with the
same step: their factors and bias from their ratings, the movies fixed.
"""

import json
import logging
from os import PathLike
from typing import NamedTuple

import numpy as np

logger = logging.getLogger(__name__)

# A movie with fewer MovieLens ratings than this has factors learned from too little: its
# prediction comes from the fallback (v1's predicted stars) instead.
MIN_RATINGS = 20
# The rate feed: how much the stars the model predicts for a movie count next to its popularity
# (both 0 to 1). Checked by simulating onboarding on MovieLens users (`recommender.feed_compare`).
FEED_WEIGHT = 1.0


class Model(NamedTuple):
    # Catalog movies the model knows, sorted, and their rows below.
    tmdb_ids: np.ndarray
    factors: np.ndarray
    biases: np.ndarray
    # MovieLens ratings each movie was trained on.
    rating_counts: np.ndarray
    # The average rating in the training data.
    average: float
    # How strongly factors and biases are pulled towards 0, per rating.
    regularization: float
    version: str


def ridge(factors: np.ndarray, targets: np.ndarray, penalty: float) -> tuple[np.ndarray, float]:
    """The weights and bias that best explain `targets` from the rows of `factors`:
    least squares, with `penalty` × (weights² + bias²) added so few ratings give small values.

    For a user, `factors` are the rated movies' factors and `targets` the ratings minus the
    average and the movies' biases; for a movie, the other way round."""
    weights, bias, _ = _ridge(factors, targets, penalty)
    return weights, bias


def _ridge(factors: np.ndarray, targets: np.ndarray, penalty: float):
    """`ridge`, also returning the inverse of its system's matrix (for leave-one-out)."""
    count, size = factors.shape
    # Each row is [factors, 1]: the 1 carries the bias.
    gram = np.empty((size + 1, size + 1))
    gram[:size, :size] = factors.T @ factors
    sums = factors.sum(axis=0)
    gram[:size, size] = gram[size, :size] = sums
    gram[size, size] = count
    gram[np.diag_indices(size + 1)] += penalty
    inverse = np.linalg.inv(gram)
    solution = inverse @ np.append(factors.T @ targets, targets.sum())
    return solution[:size], float(solution[size]), inverse


def fold_in(model: Model, rows: np.ndarray, stars: np.ndarray) -> tuple[np.ndarray, float]:
    """A new user's factors and bias from their stars for the model's movies at `rows`."""
    weights, bias, _ = _fold_in(model, rows, stars)
    return weights, bias


def _fold_in(model: Model, rows: np.ndarray, stars: np.ndarray):
    factors = model.factors[rows].astype(np.float64)
    targets = np.asarray(stars, dtype=np.float64) - model.average - model.biases[rows]
    return _ridge(factors, targets, model.regularization * len(rows))


def predict_catalog(
    model: Model, tmdb_ids: np.ndarray, ratings: dict[int, float], fallback: np.ndarray
) -> np.ndarray:
    """Predicted stars, 1 to 5, for each movie in `tmdb_ids`, for a user with `ratings`.

    Movies the model does not know, or knows from fewer than MIN_RATINGS ratings, get
    `fallback` (one value per movie). A rated movie is predicted from the user's other ratings,
    as if it were left out. Without a usable rating, everything is the fallback."""
    result = np.asarray(fallback, dtype=np.float64).copy()
    rows = _rows(model, tmdb_ids)
    usable = rows >= 0
    usable[usable] = model.rating_counts[rows[usable]] >= MIN_RATINGS
    rated_rows = _rows(model, np.array(list(ratings), dtype=np.int64))
    keep = rated_rows >= 0
    keep[keep] = model.rating_counts[rated_rows[keep]] >= MIN_RATINGS
    if keep.any():
        rated_rows = rated_rows[keep]
        stars = np.array(list(ratings.values()), dtype=np.float64)[keep]
        weights, bias, inverse = _fold_in(model, rated_rows, stars)
        predicted = model.average + bias + model.biases + model.factors @ weights
        predicted[rated_rows] = _left_out(model, rated_rows, stars, weights, bias, inverse)
        result[usable] = predicted[rows[usable]]
    return np.clip(result, 1, 5)


def _left_out(model, rows, stars, weights, bias, inverse) -> np.ndarray:
    """Each rated movie's prediction from the other ratings, without solving again: for this
    kind of fit, leaving rating i out changes its fitted value to (fit − h × target) / (1 − h),
    where h is how much rating i pulls on its own fit. Exact for a refit with the same penalty;
    a fold-in of the other n − 1 ratings would use a penalty one rating smaller, which changes
    the prediction by at most 0.02 stars on the trained model."""
    design = _design(model, rows)
    pull = np.einsum("ij,jk,ik->i", design, inverse, design)
    targets = stars - model.average - model.biases[rows]
    fit = design @ np.append(weights, bias)
    return model.average + model.biases[rows] + (fit - pull * targets) / (1 - pull)


def pick_liked(
    model: Model, ratings: dict[int, float], candidates: np.ndarray, limit: int, weight: float
) -> list[int] | None:
    """The rate feed with v2, by the stars it predicts: which `candidates` (most popular first)
    to ask about next, as indexes, best first. None without a rated movie the model can use.

    A candidate scores its popularity plus `weight` × its predicted stars (both 0 to 1): people
    mostly watch what they expect to like, so these are likely seen."""
    rated_rows = _rows(model, np.array(list(ratings), dtype=np.int64))
    usable = rated_rows >= 0
    usable[usable] = model.rating_counts[rated_rows[usable]] >= MIN_RATINGS
    if not usable.any():
        return None
    count = len(candidates)
    neutral = np.full(count, model.average)
    stars = predict_catalog(model, np.asarray(candidates, dtype=np.int64), ratings, neutral)
    popularity = 1 - np.arange(count) / max(count, 1)
    scores = popularity + weight * (stars - 1) / 4
    return np.argsort(-scores, kind="stable")[:limit].tolist()


def _design(model: Model, rows: np.ndarray) -> np.ndarray:
    """Each movie's factors and a 1 for the bias, as in the fold-in fit."""
    return np.hstack([model.factors[rows], np.ones((len(rows), 1))]).astype(np.float64)


def _rows(model: Model, tmdb_ids: np.ndarray) -> np.ndarray:
    """Each movie's row in the model, -1 for movies it does not know."""
    positions = np.searchsorted(model.tmdb_ids, tmdb_ids)
    positions = np.minimum(positions, len(model.tmdb_ids) - 1)
    return np.where(model.tmdb_ids[positions] == tmdb_ids, positions, -1)


def train(
    users: np.ndarray,
    movies: np.ndarray,
    ratings: np.ndarray,
    *,
    tmdb_ids: np.ndarray,
    factors: int,
    regularization: float,
    iterations: int,
    seed: int = 0,
    version: str = "",
) -> Model:
    """Alternating least squares on ratings given as three equal arrays: user index, movie index
    (a row of `tmdb_ids`, which must be sorted) and stars."""
    rng = np.random.default_rng(seed)
    ratings = ratings.astype(np.float64)
    average = float(ratings.mean())
    user_count, movie_count = int(users.max()) + 1, len(tmdb_ids)
    user_factors = np.zeros((user_count, factors))
    user_biases = np.zeros(user_count)
    movie_factors = rng.normal(0, 0.1, (movie_count, factors))
    movie_biases = np.zeros(movie_count)
    by_user, by_movie = _groups(users, user_count), _groups(movies, movie_count)
    for iteration in range(iterations):
        _solve_all(
            by_user, movies, ratings - average, movie_factors, movie_biases,
            user_factors, user_biases, regularization,
        )  # fmt: skip
        _solve_all(
            by_movie, users, ratings - average, user_factors, user_biases,
            movie_factors, movie_biases, regularization,
        )  # fmt: skip
        error = _rmse(users, movies, ratings, average, user_factors, user_biases,
                      movie_factors, movie_biases)  # fmt: skip
        logger.info("pass %d of %d: training RMSE %.4f", iteration + 1, iterations, error)
    return Model(
        tmdb_ids=np.asarray(tmdb_ids, dtype=np.int64),
        factors=movie_factors.astype(np.float32),
        biases=movie_biases.astype(np.float32),
        rating_counts=np.bincount(movies, minlength=movie_count).astype(np.int64),
        average=average,
        regularization=regularization,
        version=version,
    )


# Ratings at a time when measuring the error: all 26 M at once would need gigabytes.
CHUNK = 1_000_000


def _rmse(users, movies, ratings, average, user_factors, user_biases, movie_factors, movie_biases):
    """How far the model's predictions are from the training ratings, in stars."""
    squares = 0.0
    for start in range(0, len(ratings), CHUNK):
        u, m = users[start : start + CHUNK], movies[start : start + CHUNK]
        predicted = (
            average
            + user_biases[u]
            + movie_biases[m]
            + np.einsum("ij,ij->i", user_factors[u], movie_factors[m])
        )
        squares += float(np.sum((predicted - ratings[start : start + CHUNK]) ** 2))
    return np.sqrt(squares / len(ratings))


def _groups(index: np.ndarray, count: int) -> tuple[np.ndarray, np.ndarray]:
    """The ratings of each user (or movie): order[starts[i]:starts[i + 1]] for entity i."""
    order = np.argsort(index, kind="stable")
    starts = np.searchsorted(index[order], np.arange(count + 1))
    return order, starts


def _solve_all(groups, other, centered, other_factors, other_biases, out_factors, out_biases, reg):
    """One half of an ALS pass: every user (or movie) solved with the other side fixed."""
    order, starts = groups
    for entity in range(len(starts) - 1):
        ratings = order[starts[entity] : starts[entity + 1]]
        if len(ratings) == 0:
            continue
        rows = other[ratings]
        targets = centered[ratings] - other_biases[rows]
        out_factors[entity], out_biases[entity] = ridge(
            other_factors[rows], targets, reg * len(ratings)
        )


def save_model(path: str | PathLike, model: Model, report: dict) -> None:
    """One .npz file: the arrays, and the settings and holdout results as JSON."""
    about = {
        "version": model.version,
        "average": model.average,
        "regularization": model.regularization,
        "report": report,
    }
    with open(path, "wb") as file:
        np.savez(
            file,
            tmdb_ids=model.tmdb_ids,
            factors=model.factors,
            biases=model.biases,
            rating_counts=model.rating_counts,
            about=np.array(json.dumps(about)),
        )


def load_model(path: str | PathLike) -> Model | None:
    """The model in the file, or None if there is none or it cannot be read."""
    try:
        with np.load(path, allow_pickle=False) as data:
            about = json.loads(str(data["about"]))
            model = Model(
                tmdb_ids=data["tmdb_ids"].astype(np.int64),
                factors=data["factors"].astype(np.float32),
                biases=data["biases"].astype(np.float32),
                rating_counts=data["rating_counts"].astype(np.int64),
                average=float(about["average"]),
                regularization=float(about["regularization"]),
                version=str(about["version"]),
            )
    except FileNotFoundError:
        return None
    except Exception:
        logger.exception("the model file %s cannot be read", path)
        return None
    if not _consistent(model):
        logger.error("the model file %s is inconsistent", path)
        return None
    return model


def _consistent(model: Model) -> bool:
    """Whether the arrays fit together: one row per movie, ids sorted, every number finite. A
    file that does not would make every recompute fail, v1's lists included."""
    count = len(model.tmdb_ids)
    return (
        model.factors.ndim == 2
        and len(model.factors) == len(model.biases) == len(model.rating_counts) == count
        and bool(np.all(np.diff(model.tmdb_ids) > 0))
        and bool(np.isfinite(model.factors).all() and np.isfinite(model.biases).all())
        and np.isfinite(model.average)
        and np.isfinite(model.regularization)
    )
