"""The math of recommender v1, kept apart from the database so it can be tested on its own.

Every movie is a vector of length 1 (its embedding, centered). Two movies are alike when their
vectors point the same way: the dot product, called cosine similarity, is near 1.
"""

from collections.abc import Sequence

import numpy as np

# How much a candidate's likeness to movies already answered counts against its popularity.
SIMILARITY_PENALTY = 0.5
# A movie's predicted stars come from this many rated movies most like it. With the next two,
# tuned on one user's 51 ratings, each predicted from the others: off by 0.74 stars on average,
# against 0.86 when always predicting the user's average.
NEIGHBOURS = 10
# Pulls a movie towards the user's average when its neighbours are only a little alike: like
# one extra rated movie at the average, with similarity 0.05. Similarities between movies are
# small (the nearest rated movie is typically 0.1 to 0.2), so a larger pull flattens every
# prediction to the average.
SHRINKAGE = 0.05


def center(vectors: np.ndarray) -> np.ndarray:
    """Subtracts the mean of all movies, then scales each to length 1.

    Embeddings of any two movies are fairly alike, because all are about movies. Without the
    shared part, the similarity reflects what makes each movie different."""
    centered = vectors - vectors.mean(axis=0)
    return _unit_rows(centered)


def taste_vector(rated: Sequence[tuple[np.ndarray, int]]) -> np.ndarray | None:
    """The user's profile from (centered movie vector, stars) pairs, or None if there is none.

    Each movie is weighted by stars - 3: 5 stars pulls towards it twice as much as 4, 1 star
    pushes away, 3 stars is neutral. If every rating is 3 stars, their plain mean is used."""
    if not rated:
        return None
    vectors = np.stack([vector for vector, _ in rated])
    weights = np.array([stars - 3 for _, stars in rated], dtype=np.float64)
    if not weights.any():
        weights = np.ones_like(weights)
    profile = weights @ vectors / np.abs(weights).sum()
    length = np.linalg.norm(profile)
    # Ratings that cancel out, e.g. 5 and 1 star for the same movie, say nothing.
    return None if length < 1e-6 else (profile / length).astype(np.float32)


def predicted_stars(similarity: np.ndarray, stars: np.ndarray) -> np.ndarray:
    """How many stars the user would likely give each movie.

    `similarity` has a row per movie to predict and a column per rated movie; `stars` are the
    user's ratings of those. Each movie is predicted from the NEIGHBOURS rated movies most like
    it: their stars averaged, weighted by likeness. Unlike movies (similarity 0 or less) say
    nothing. SHRINKAGE pulls a movie whose neighbours are only a little alike towards the user's
    average, so one faint likeness cannot give 5 stars."""
    average = float(stars.mean())
    weights = np.clip(similarity, 0, None)
    if weights.shape[1] > NEIGHBOURS:
        # Zero all but the NEIGHBOURS largest weights in each row.
        smaller = np.argpartition(-weights, NEIGHBOURS, axis=1)[:, NEIGHBOURS:]
        np.put_along_axis(weights, smaller, 0, axis=1)
    return (weights @ stars + SHRINKAGE * average) / (weights.sum(axis=1) + SHRINKAGE)


def similarity_ranks(similarities: np.ndarray) -> np.ndarray:
    """ "Similarity" method: each movie's place when sorted by similarity to the profile, 1 for
    the most similar. Equal similarities keep their input order."""
    ranks = np.empty(len(similarities), dtype=int)
    ranks[np.argsort(-similarities, kind="stable")] = np.arange(1, len(similarities) + 1)
    return ranks


def similarity_percentages(similarities: np.ndarray) -> np.ndarray:
    """ "Similarity" method: match % is the movie's rank among all of them by similarity to the
    profile, scaled to 1-99. 90 % means a better match than about 90 % of the catalog. Follows
    `similarity_ranks`, so a better rank never has a lower match %."""
    count = len(similarities)
    if count == 1:
        return np.array([99])
    beaten = count - similarity_ranks(similarities)  # 0 for the least similar
    return np.floor(1 + 98 * beaten / (count - 1) + 0.5).astype(int)


def predicted_percentages(predicted: np.ndarray) -> np.ndarray:
    """ "Predicted rating" method: match % from predicted stars. 5 stars is 99 %, 3 stars 50 %,
    1 star 1 %."""
    return np.clip(np.floor(1 + 98 * (predicted - 1) / 4 + 0.5), 1, 99).astype(int)


def predicted_ranks(predicted: np.ndarray, similarity: np.ndarray) -> np.ndarray:
    """ "Predicted rating" method: each movie's place in the list, 1 for the best. By predicted
    stars, then by similarity to the profile; equal on both, the input order is kept."""
    order = np.lexsort((-similarity, -predicted))  # The last key sorts first; lexsort is stable.
    ranks = np.empty(len(predicted), dtype=int)
    ranks[order] = np.arange(1, len(predicted) + 1)
    return ranks


def pick_to_rate(candidates: np.ndarray, answered: np.ndarray, limit: int) -> list[int]:
    """Which candidates to ask about next, as indexes into `candidates`, best first.

    `candidates` are ordered by popularity, most popular first: people have likely seen those.
    A candidate loses points for being like a movie already answered (rated or not seen), or
    already picked, so each answer teaches something new about the user's taste."""
    count = len(candidates)
    if count == 0:
        return []
    popularity = 1 - np.arange(count) / count
    # Each candidate's highest similarity to anything answered or picked so far.
    nearest = np.zeros(count)
    if len(answered):
        nearest = np.maximum(nearest, (candidates @ answered.T).max(axis=1))
    picked: list[int] = []
    available = np.ones(count, dtype=bool)
    for _ in range(min(limit, count)):
        scores = np.where(available, popularity - SIMILARITY_PENALTY * nearest, -np.inf)
        best = int(scores.argmax())
        picked.append(best)
        available[best] = False
        nearest = np.maximum(nearest, candidates @ candidates[best])
    return picked


def _unit_rows(vectors: np.ndarray) -> np.ndarray:
    lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
    return (vectors / np.where(lengths == 0, 1, lengths)).astype(np.float32)
