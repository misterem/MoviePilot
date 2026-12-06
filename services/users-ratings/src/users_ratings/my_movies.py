"""The signed-in user's ratings, watchlist and "haven't seen" answers.

Every path is under /me and takes the user from the session cookie, so no request can name
another user.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Path, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy import delete, exists, func, select
from sqlalchemy.dialects.postgresql import insert

from moviepilot_common import ProblemError

from .auth import MAX_ID, SessionDep, UserDep
from .models import NotSeen, Rating, User, WatchlistEntry

router = APIRouter(prefix="/me", tags=["my movies"])
TmdbId = Annotated[int, Path(ge=1, le=MAX_ID)]


class Stars(BaseModel):
    stars: StrictInt = Field(ge=1, le=5)


class RatingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    tmdb_id: int
    stars: int
    updated_at: datetime


class WatchlistOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    tmdb_id: int
    added_at: datetime


class NotSeenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    tmdb_id: int
    answered_at: datetime


class MyMovies(BaseModel):
    """Newest first."""

    ratings: list[RatingOut]
    watchlist: list[WatchlistOut]
    not_seen: list[NotSeenOut]


@router.get("/movies")
def my_movies(user: UserDep, session: SessionDep) -> MyMovies:
    def newest_first(model, column):
        query = select(model).where(model.user_id == user.id)
        return session.scalars(query.order_by(column.desc(), model.tmdb_id)).all()

    return MyMovies(
        ratings=[RatingOut.model_validate(r) for r in newest_first(Rating, Rating.updated_at)],
        watchlist=[
            WatchlistOut.model_validate(w)
            for w in newest_first(WatchlistEntry, WatchlistEntry.added_at)
        ],
        not_seen=[NotSeenOut.model_validate(n) for n in newest_first(NotSeen, NotSeen.answered_at)],
    )


@router.put("/ratings/{tmdb_id}")
def rate(
    tmdb_id: TmdbId, body: Stars, user: UserDep, session: SessionDep, request: Request
) -> RatingOut:
    """Saves the rating, then asks the recommender to recompute. The rating stays saved even
    if the recommender is down. Rating a movie also clears "haven't seen" and the watchlist."""
    user_id = _lock(session, user)
    upsert = insert(Rating).values(user_id=user_id, tmdb_id=tmdb_id, stars=body.stars)
    rating = session.scalars(
        upsert.on_conflict_do_update(
            index_elements=[Rating.user_id, Rating.tmdb_id],
            set_={"stars": upsert.excluded.stars, "updated_at": func.now()},
        ).returning(Rating)
    ).one()
    saved = RatingOut.model_validate(rating)
    for model in (NotSeen, WatchlistEntry):
        session.execute(delete(model).where(model.user_id == user_id, model.tmdb_id == tmdb_id))
    snapshot = _all_ratings(session, user_id)
    session.commit()
    _recompute(request, session, user_id, snapshot)
    return saved


@router.delete("/ratings/{tmdb_id}", status_code=204)
def remove_rating(tmdb_id: TmdbId, user: UserDep, session: SessionDep, request: Request) -> None:
    user_id = _lock(session, user)
    session.execute(delete(Rating).where(Rating.user_id == user_id, Rating.tmdb_id == tmdb_id))
    snapshot = _all_ratings(session, user_id)
    session.commit()
    _recompute(request, session, user_id, snapshot)


@router.put("/watchlist/{tmdb_id}", status_code=204)
def add_to_watchlist(tmdb_id: TmdbId, user: UserDep, session: SessionDep) -> None:
    """A rated movie can be added too: to see it again."""
    session.execute(
        insert(WatchlistEntry).values(user_id=user.id, tmdb_id=tmdb_id).on_conflict_do_nothing()
    )
    session.commit()


@router.delete("/watchlist/{tmdb_id}", status_code=204)
def remove_from_watchlist(tmdb_id: TmdbId, user: UserDep, session: SessionDep) -> None:
    session.execute(
        delete(WatchlistEntry).where(
            WatchlistEntry.user_id == user.id, WatchlistEntry.tmdb_id == tmdb_id
        )
    )
    session.commit()


@router.put("/not-seen/{tmdb_id}", status_code=204)
def answer_not_seen(tmdb_id: TmdbId, user: UserDep, session: SessionDep) -> None:
    """Refused for a rated movie, so a stray click cannot delete a rating."""
    _lock(session, user)
    rated = exists().where(Rating.user_id == user.id, Rating.tmdb_id == tmdb_id)
    if session.scalar(select(rated)):
        raise ProblemError(409, "already_rated", "You rated this movie, so you have seen it")
    session.execute(
        insert(NotSeen).values(user_id=user.id, tmdb_id=tmdb_id).on_conflict_do_nothing()
    )
    session.commit()


@router.delete("/not-seen/{tmdb_id}", status_code=204)
def remove_not_seen(tmdb_id: TmdbId, user: UserDep, session: SessionDep) -> None:
    session.execute(delete(NotSeen).where(NotSeen.user_id == user.id, NotSeen.tmdb_id == tmdb_id))
    session.commit()


def _lock(session: SessionDep, user: User) -> int:
    """Locks the user's row until commit, so a rating and a "haven't seen" for the same movie
    cannot both be saved by requests that arrive at the same moment."""
    session.execute(select(User.id).where(User.id == user.id).with_for_update())
    return user.id


def _all_ratings(session: SessionDep, user_id: int) -> dict:
    """All of the user's ratings and when they were read. Called with the user's row locked, so
    a later change always reads a later time; the recommender ignores a call older than the
    last one it took, so calls that arrive out of order cannot bring back an old rating."""
    ratings = session.scalars(select(Rating).where(Rating.user_id == user_id)).all()
    return {
        "ratings": [{"tmdb_id": r.tmdb_id, "stars": r.stars} for r in ratings],
        # clock_timestamp(), unlike now(), is the time of this statement, not of the
        # transaction's start.
        "as_of": session.scalar(select(func.clock_timestamp())).isoformat(),
    }


def _recompute(request: Request, session: SessionDep, user_id: int, snapshot: dict) -> None:
    """Sends all ratings, so a missed call is made up by the next one."""
    # Give the connection back before waiting on another service.
    session.close()
    request.app.state.recommender.recompute(user_id, snapshot)
