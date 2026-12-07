"""What the UI reads: the "For you" list, one movie's match %, and movies to rate next."""

from datetime import datetime
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel
from sqlalchemy import exists, select

from moviepilot_common import ProblemError

from .auth import MAX_ID, OwnUserId, session_cookie
from .models import Method, MovieVector, Recommendation, TasteProfile
from .profiles import SessionDep
from .taste import pick_to_rate
from .vectors import require_embeddings

router = APIRouter(prefix="/recommendations/{user_id}", tags=["recommendations"])

RATINGS_FOR_A_LIST = 10
# Onboarding asks about the most popular unanswered movies: people have likely seen them.
POOL_SIZE = 1000


MethodQuery = Annotated[
    Method, Query(description="How to score movies. Each method has its own list.")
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
        503: {"description": "No embeddings yet, none for the rated movies, or no list yet"},
    },
)
def recommendations(
    user_id: OwnUserId,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    method: MethodQuery = "predicted",
) -> RecommendationList:
    """The "For you" list, read from what the last recompute stored."""
    profile = _profile_with_a_list(session, user_id)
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
        503: {"description": "No embeddings yet, none for the rated movies, or no list yet"},
    },
)
def movie_match(
    user_id: OwnUserId,
    tmdb_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    session: SessionDep,
    method: MethodQuery = "predicted",
) -> Match:
    """The user's match % for one movie, rated or not."""
    _profile_with_a_list(session, user_id)
    row = session.get(Recommendation, (user_id, method, tmdb_id))
    if row is None:
        _require_list(session, user_id, method)
        raise ProblemError(404, "movie_not_found", "This movie has no match yet")
    return Match(tmdb_id=tmdb_id, match_pct=row.match_pct, method=method)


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
    them now. Of the most popular of the rest, picks well-known ones unlike those answered."""
    require_embeddings(session)
    answered = request.app.state.users_ratings.answered(token)
    has_vector = MovieVector.centered.is_not(None)
    candidates = session.execute(
        select(MovieVector.tmdb_id, MovieVector.centered)
        .where(has_vector, MovieVector.tmdb_id.not_in(answered))
        .order_by(MovieVector.popularity_rank, MovieVector.tmdb_id)
        .limit(POOL_SIZE)
    ).all()
    answered_vectors = session.scalars(
        select(MovieVector.centered).where(has_vector, MovieVector.tmdb_id.in_(answered))
    ).all()
    picks = pick_to_rate(
        _matrix([vector for _, vector in candidates]), _matrix(answered_vectors), limit
    )
    return ToRateList(items=[ToRate(tmdb_id=candidates[i].tmdb_id) for i in picks])


def _matrix(vectors) -> np.ndarray:
    return np.stack(vectors) if len(vectors) else np.empty((0, 0))
