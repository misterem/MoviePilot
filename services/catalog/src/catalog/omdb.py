"""Endpoints for the OMDB job: hand out movies within the daily limit, and store scores."""

import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert

from moviepilot_common import ProblemError

from .language_codes import code_for
from .models import Movie, OmdbUsage
from .movies import MAX_ID, SessionDep

MAX_RESERVATION = 20
# OMDB allows 1,000 calls per UTC day. One reservation can be used just after midnight, so that many
# calls are held back.
DAILY_LIMIT = 1000 - MAX_RESERVATION
# A movie whose call failed, or was reserved by a job that stopped, is offered again after this.
RETRY_AFTER = timedelta(hours=1)


def require_secret(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> None:
    expected = request.app.state.enricher_secret
    given = credentials.credentials if credentials else ""
    if not secrets.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(401, "Wrong or missing secret", {"WWW-Authenticate": "Bearer"})


router = APIRouter(prefix="/omdb", tags=["omdb job"], dependencies=[Depends(require_secret)])


def utc_now() -> datetime:
    return datetime.now(UTC)


class ReservationRequest(BaseModel):
    limit: int = Field(ge=1, le=MAX_RESERVATION)


class ReservedMovie(BaseModel):
    tmdb_id: int
    imdb_id: str


class Reservation(BaseModel):
    movies: list[ReservedMovie]
    remaining_today: int


LanguageName = Annotated[str, Field(min_length=1, max_length=40)]


class Scores(BaseModel):
    """All empty means OMDB does not have the movie."""

    imdb_rating: float | None = Field(None, ge=0, le=10)
    metacritic: int | None = Field(None, ge=0, le=100)
    languages: list[LanguageName] | None = Field(
        None,
        max_length=20,
        description="IMDb's language names, the main one first. Left out: kept as they are",
    )


@router.post("/reservations")
def reserve(
    body: ReservationRequest, session: SessionDep, now: Annotated[datetime, Depends(utc_now)]
) -> Reservation:
    """Counts the calls before they are made, so a crash cannot exceed the daily limit."""
    today = now.date()
    session.execute(insert(OmdbUsage).values(day=today, calls=0).on_conflict_do_nothing())
    # Locked until commit: two jobs cannot reserve the same movies or the same calls.
    usage = session.scalars(select(OmdbUsage).where(OmdbUsage.day == today).with_for_update()).one()
    left = max(0, DAILY_LIMIT - usage.calls)
    movies = session.scalars(
        select(Movie)
        .where(
            # Fetched before the languages were kept: fetched again, once.
            or_(Movie.omdb_fetched_at.is_(None), Movie.imdb_languages.is_(None)),
            Movie.imdb_id.is_not(None),
            or_(
                Movie.omdb_attempted_at.is_(None),
                Movie.omdb_attempted_at <= now - RETRY_AFTER,
            ),
        )
        .order_by(Movie.tmdb_votes.desc(), Movie.tmdb_id)
        .limit(min(body.limit, left))
    ).all()
    for movie in movies:
        movie.omdb_attempted_at = now
    usage.calls += len(movies)
    reservation = Reservation(
        movies=[ReservedMovie(tmdb_id=m.tmdb_id, imdb_id=m.imdb_id) for m in movies],
        remaining_today=left - len(movies),
    )
    session.commit()
    return reservation


@router.put("/scores/{tmdb_id}", status_code=204)
def store_scores(
    tmdb_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    scores: Scores,
    session: SessionDep,
    now: Annotated[datetime, Depends(utc_now)],
) -> None:
    movie = session.get(Movie, tmdb_id)
    if movie is None:
        raise ProblemError(404, "movie_not_found", "This movie is not in the catalog")
    movie.imdb_rating = scores.imdb_rating
    movie.metacritic = scores.metacritic
    if scores.languages is not None:
        movie.imdb_languages = scores.languages
        movie.main_language = code_for(scores.languages[0]) if scores.languages else None
    movie.omdb_fetched_at = now
    session.commit()
