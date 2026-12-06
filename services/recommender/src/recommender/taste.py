"""The math of recommender v1, kept apart from the database so it can be tested on its own.

Every movie is a vector of length 1 (its embedding, centered). Two movies are alike when their
vectors point the same way: the dot product, called cosine similarity, is near 1.
"""

from collections.abc import Sequence

import numpy as np

# How much a candidate's likeness to movies already answered counts against its popularity.
SIMILARITY_PENALTY = 0.5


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


def match_ranks(similarities: np.ndarray) -> np.ndarray:
    """Each movie's place when sorted by similarity to the profile: 1 for the most similar.
    Equal similarities keep their input order."""
    ranks = np.empty(len(similarities), dtype=int)
    ranks[np.argsort(-similarities, kind="stable")] = np.arange(1, len(similarities) + 1)
    return ranks


def match_percentages(similarities: np.ndarray) -> np.ndarray:
    """Match % for each movie: its rank among all of them by similarity to the profile, scaled to
    1-99. 90 % means a better match than about 90 % of the catalog. Follows `match_ranks`, so a
    better rank never has a lower match %."""
    count = len(similarities)
    if count == 1:
        return np.array([99])
    beaten = count - match_ranks(similarities)  # 0 for the least similar
    return np.floor(1 + 98 * beaten / (count - 1) + 0.5).astype(int)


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
