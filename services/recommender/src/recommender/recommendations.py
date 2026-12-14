"""What the UI reads: the "For you" list, one movie's match %, and movies to rate next."""

from datetime import datetime
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import exists, select

from moviepilot_common import ProblemError

from .auth import MAX_ID, OwnUserId, session_cookie
from .mf import FEED_WEIGHT, pick_liked
from .model_file import current_model, default_method
from .models import Method, MovieVector, Recommendation, TasteProfile
from .profiles import SessionDep
from .taste import pick_to_rate
from .vectors import catalog_vectors, require_embeddings

router = APIRouter(prefix="/recommendations/{user_id}", tags=["recommendations"])

RATINGS_FOR_A_LIST = 10
# Onboarding asks about the most popular unanswered movies: people have likely seen them.
POOL_SIZE = 1000
# Ranking with `like`: how many of the given movies most like those are kept.
LIKE_POOL = 50


# Left out, it is None (a query string cannot say "null", so the contract shows only the names).
MethodQuery = Annotated[
    Method,
    Query(
        description="How to score movies; each method has its own list. Left out: collaborative"
        " while its model is loaded, else predicted. The response says which."
    ),
]


class Match(BaseModel):
    tmdb_id: int
    match_pct: int
    method: Method


class RecommendationList(BaseModel):
    """Best match first. Rated movies are left out."""

    items: list[Match]
    method: Method
    rating_count: int
    model_version: str | None
    computed_at: datetime | None


class Neighbour(BaseModel):
    tmdb_id: int
    stars: int
    # Cosine similarity of the centered embeddings, -1 to 1.
    similarity: float


class NeighbourList(BaseModel):
    """Liked movies (4–5 stars) most like it first; then, if one is closer than the least alike
    of those, the most alike disliked movie (1–2 stars). With nothing liked, the nearest rated
    movies whatever their stars. The movie itself is left out."""

    tmdb_id: int
    items: list[Neighbour]


class RankRequest(BaseModel):
    ids: list[Annotated[int, Field(ge=1, le=MAX_ID)]] = Field(
        min_length=1, max_length=10_000, description="The movies to rank, e.g. a catalog filter's"
    )
    like: list[Annotated[int, Field(ge=1, le=MAX_ID)]] = Field(
        default=[],
        max_length=3,
        description=f"Keep only the {LIKE_POOL} given movies most like these, by embedding",
    )
    limit: int = Field(default=10, ge=1, le=30)
    based_on: int = Field(
        default=0,
        ge=0,
        le=5,
        description="With each movie, up to this many of the user's rated movies most like it,"
        " chosen as by /neighbours",
    )


class RankedMatch(Match):
    # With `like`: cosine similarity to those movies, -1 to 1.
    similarity: float | None
    based_on: list[Neighbour] = []


class RankedList(BaseModel):
    """Best match first. Rated movies and the `like` movies are left out."""

    items: list[RankedMatch]
    method: Method


class ToRate(BaseModel):
    tmdb_id: int


class ToRateList(BaseModel):
    """Ask about the first one next."""

    items: list[ToRate]


def _profile_with_a_list(session: SessionDep, user_id: int) -> TasteProfile:
    require_embeddings(session)
    profile = session.get(TasteProfile, user_id)
    count = profile.rating_count if profile else 0
    if profile is None or count < RATINGS_FOR_A_LIST:
        more = RATINGS_FOR_A_LIST - count
        raise ProblemError(
            409,
            "need_more_ratings",
            f"Rate at least {RATINGS_FOR_A_LIST} movies first",
            f"Rate {more} more {'movie' if more == 1 else 'movies'} to open your list",
        )
    if profile.vector is None:
        # None of the rated movies has an embedding yet, e.g. the embed job stopped early.
        raise ProblemError(503, "profile_not_ready", "Your list is not ready yet")
    return profile


def _resolve(method: Method | None) -> Method:
    """The method asked for, or the default; collaborative needs the v2 model file."""
    if method is None:
        return default_method()
    if method == "collaborative" and current_model() is None:
        raise ProblemError(
            503, "model_missing", "This method is not available", "The v2 model is not loaded"
        )
    return method


def _require_list(session: SessionDep, user_id: int, method: Method) -> None:
    """A list for this method may be missing, e.g. stored before the method existed and not yet
    rebuilt. That is not the same as having rated every movie."""
    stored = exists().where(Recommendation.user_id == user_id, Recommendation.method == method)
    if not session.scalar(select(stored)):
        raise ProblemError(503, "profile_not_ready", "Your list is not ready yet")


@router.get(
    "",
    responses={
        409: {"description": "Fewer than 10 ratings"},
        503: {
            "description": "No embeddings yet, none for the rated movies, no list yet, or the"
            " collaborative method's model is not loaded"
        },
    },
)
def recommendations(
    user_id: OwnUserId,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    method: MethodQuery = None,  # type: ignore[assignment]
) -> RecommendationList:
    """The "For you" list, read from what the last recompute stored."""
    profile = _profile_with_a_list(session, user_id)
    method = _resolve(method)
    rated = [int(tmdb_id) for tmdb_id in profile.ratings]
    rows = session.scalars(
        select(Recommendation)
        .where(
            Recommendation.user_id == user_id,
            Recommendation.method == method,
            Recommendation.tmdb_id.not_in(rated),
        )
        .order_by(Recommendation.rank)
        .limit(limit)
    ).all()
    if not rows:
        _require_list(session, user_id, method)
    return RecommendationList(
        items=[Match(tmdb_id=r.tmdb_id, match_pct=r.match_pct, method=method) for r in rows],
        method=method,
        rating_count=profile.rating_count,
        model_version=rows[0].model_version if rows else None,
        computed_at=rows[0].computed_at if rows else None,
    )


@router.get(
    "/movies/{tmdb_id}",
    responses={
        409: {"description": "Fewer than 10 ratings"},
        503: {
            "description": "No embeddings yet, none for the rated movies, no list yet, or the"
            " collaborative method's model is not loaded"
        },
    },
)
def movie_match(
    user_id: OwnUserId,
    tmdb_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    session: SessionDep,
    method: MethodQuery = None,  # type: ignore[assignment]
) -> Match:
    """The user's match % for one movie, rated or not."""
    _profile_with_a_list(session, user_id)
    method = _resolve(method)
    row = session.get(Recommendation, (user_id, method, tmdb_id))
    if row is None:
        _require_list(session, user_id, method)
        raise ProblemError(404, "movie_not_found", "This movie has no match yet")
    return Match(tmdb_id=tmdb_id, match_pct=row.match_pct, method=method)


@router.get(
    "/movies/{tmdb_id}/neighbours",
    responses={
        404: {"description": "The movie has no embedding"},
        409: {"description": "Fewer than 10 ratings"},
        503: {"description": "No embeddings yet, or none for the rated movies"},
    },
)
def neighbours(
    user_id: OwnUserId,
    tmdb_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=10, description="How many liked movies")] = 3,
) -> NeighbourList:
    """The user's rated movies most like this one: what "Why you'll like it" is based on."""
    profile = _profile_with_a_list(session, user_id)
    ids, _ = catalog_vectors(session)
    if tmdb_id not in {int(movie) for movie in ids}:
        raise ProblemError(404, "movie_not_found", "This movie has no embedding")
    return NeighbourList(
        tmdb_id=tmdb_id, items=_neighbours(session, profile, [tmdb_id], limit)[tmdb_id]
    )


def _neighbours(
    session: SessionDep, profile: TasteProfile, movies: list[int], limit: int
) -> dict[int, list[Neighbour]]:
    """{movie: the user's rated movies most like it}, chosen as NeighbourList says. One matrix
    product for all the movies; one without an embedding gets none."""
    ids, matrix = catalog_vectors(session)
    row = {int(movie): i for i, movie in enumerate(ids)}
    rated = [(int(movie), stars) for movie, stars in profile.ratings.items() if int(movie) in row]
    known = [movie for movie in movies if movie in row]
    found: dict[int, list[Neighbour]] = {movie: [] for movie in movies}
    if not rated or not known:
        return found
    # Centered vectors have length 1, so the dot product is the cosine similarity.
    similarity = matrix[[row[movie] for movie in known]] @ matrix[[row[m] for m, _ in rated]].T
    for movie, sims in zip(known, similarity, strict=True):
        by_likeness = sorted(
            (
                Neighbour(tmdb_id=other, stars=stars, similarity=round(float(sim), 4))
                for (other, stars), sim in zip(rated, sims, strict=True)
                if other != movie
            ),
            key=lambda n: (-n.similarity, n.tmdb_id),
        )
        liked = [n for n in by_likeness if n.stars >= 4][:limit]
        if not liked:
            found[movie] = by_likeness[:limit]
            continue
        disliked = [n for n in by_likeness if n.stars <= 2][:1]
        if disliked and disliked[0].similarity > liked[-1].similarity:
            liked.append(disliked[0])
        found[movie] = liked
    return found


@router.post(
    "/rank",
    responses={
        404: {"description": "None of the `like` movies has an embedding"},
        409: {"description": "Fewer than 10 ratings"},
        503: {
            "description": "No embeddings yet, none for the rated movies, no list yet, or the"
            " collaborative method's model is not loaded"
        },
    },
)
def rank(
    user_id: OwnUserId,
    body: RankRequest,
    session: SessionDep,
    method: MethodQuery = None,  # type: ignore[assignment]
) -> RankedList:
    """The given movies by the user's match: what the "What should I watch?" agent asks for,
    after filtering the catalog."""
    profile = _profile_with_a_list(session, user_id)
    method = _resolve(method)
    left_out = {int(tmdb_id) for tmdb_id in profile.ratings} | set(body.like)
    candidates = [tmdb_id for tmdb_id in dict.fromkeys(body.ids) if tmdb_id not in left_out]
    similarity: dict[int, float] = {}
    if body.like:
        similarity = _most_like(session, body.like, candidates)
        candidates = list(similarity)
    rows = session.scalars(
        select(Recommendation)
        .where(
            Recommendation.user_id == user_id,
            Recommendation.method == method,
            Recommendation.tmdb_id.in_(candidates),
        )
        .order_by(Recommendation.rank)
        .limit(body.limit)
    ).all()
    if not rows:
        _require_list(session, user_id, method)
    based_on = (
        _neighbours(session, profile, [r.tmdb_id for r in rows], body.based_on)
        if body.based_on
        else {}
    )
    return RankedList(
        items=[
            RankedMatch(
                tmdb_id=r.tmdb_id,
                match_pct=r.match_pct,
                method=method,
                similarity=similarity.get(r.tmdb_id),
                based_on=based_on.get(r.tmdb_id, []),
            )
            for r in rows
        ],
        method=method,
    )


def _most_like(session: SessionDep, like: list[int], candidates: list[int]) -> dict[int, float]:
    """{tmdb_id: similarity} of the LIKE_POOL candidates most like the `like` movies: cosine
    similarity to the mean of their centered vectors."""
    ids, matrix = catalog_vectors(session)
    row = {int(movie): i for i, movie in enumerate(ids)}
    seeds = [row[movie] for movie in like if movie in row]
    if not seeds:
        raise ProblemError(404, "movie_not_found", "This movie has no embedding")
    seed = matrix[seeds].mean(axis=0)
    seed /= np.linalg.norm(seed) or 1.0
    known = [movie for movie in candidates if movie in row]
    if not known:
        return {}
    scores = matrix[[row[movie] for movie in known]] @ seed
    best = sorted(zip(known, scores, strict=True), key=lambda pair: (-pair[1], pair[0]))
    return {movie: round(float(score), 4) for movie, score in best[:LIKE_POOL]}


@router.get("/to-rate")
def to_rate(
    user_id: OwnUserId,
    session: SessionDep,
    request: Request,
    token: Annotated[str, Depends(session_cookie)],
    limit: Annotated[int, Query(ge=1, le=20)] = 5,
) -> ToRateList:
    """Movies to ask the user about next, adapted to every answer so far. Works from 0 ratings.

    Skips every movie rated, answered "haven't seen" or on the watchlist, as users-ratings has
    them now. Of the most popular of the rest: with the v2 model and a rating, those it predicts
    the user rates highest (people mostly watch what they expect to like, so these are likely
    seen); otherwise well-known ones unlike the movies answered."""
    require_embeddings(session)
    answered = request.app.state.users_ratings.answered(token)
    has_vector = MovieVector.centered.is_not(None)
    candidates = session.execute(
        select(MovieVector.tmdb_id, MovieVector.centered)
        .where(has_vector, MovieVector.tmdb_id.not_in(answered))
        .order_by(MovieVector.popularity_rank, MovieVector.tmdb_id)
        .limit(POOL_SIZE)
    ).all()
    model = current_model()
    profile = session.get(TasteProfile, user_id)
    if model is not None and profile is not None:
        rated = {int(m): stars for m, stars in profile.ratings.items()}
        ids = np.array([c.tmdb_id for c in candidates], dtype=np.int64)
        picks = pick_liked(model, rated, ids, limit, FEED_WEIGHT)
        if picks is not None:
            return ToRateList(items=[ToRate(tmdb_id=int(ids[i])) for i in picks])
    answered_vectors = session.scalars(
        select(MovieVector.centered).where(has_vector, MovieVector.tmdb_id.in_(answered))
    ).all()
    picks = pick_to_rate(
        _matrix([vector for _, vector in candidates]), _matrix(answered_vectors), limit
    )
    return ToRateList(items=[ToRate(tmdb_id=candidates[i].tmdb_id) for i in picks])


def _matrix(vectors) -> np.ndarray:
    return np.stack(vectors) if len(vectors) else np.empty((0, 0))
