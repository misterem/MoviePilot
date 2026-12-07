"""Builds a user's taste profile from all their ratings and stores the match % for every movie.

users-ratings calls this after each rating change, with all ratings, so a missed call is made up
by the next one. The embed job calls `recompute_all` after new embeddings.
"""

from datetime import UTC, datetime
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, Request
from pydantic import AwareDatetime, BaseModel, Field, StrictInt
from sqlalchemy import delete, insert, select, update
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.orm import Session

from .auth import MAX_ID, UserId, require_internal_secret
from .models import MODEL_VERSION, Recommendation, TasteProfile
from .taste import match_percentages, match_ranks, predicted_stars, taste_vector
from .vectors import catalog_vectors

router = APIRouter(tags=["profiles"], dependencies=[Depends(require_internal_secret)])


class RatingIn(BaseModel):
    tmdb_id: StrictInt = Field(ge=1, le=MAX_ID)
    stars: StrictInt = Field(ge=1, le=5)


class AllRatings(BaseModel):
    ratings: list[RatingIn] = Field(max_length=20_000, description="All of the user's ratings")
    as_of: AwareDatetime = Field(
        description="When users-ratings read them. Older than the last recompute: ignored."
    )


def get_session(request: Request):
    with Session(request.app.state.engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


@router.post("/profiles/{user_id}/recompute", status_code=204)
def recompute_profile(user_id: UserId, body: AllRatings, session: SessionDep) -> None:
    """Replaces the user's ratings and profile, and stores a new match % for every movie.
    Ratings older than the ones already stored are ignored (still 204)."""
    recompute(session, user_id, {r.tmdb_id: r.stars for r in body.ratings}, body.as_of)
    session.commit()


def recompute(session: Session, user_id: int, ratings: dict[int, int], as_of: datetime) -> bool:
    """False, changing nothing, if the stored ratings were read after `as_of`. The caller
    commits. The profile row stays locked until then, so two recomputes for one user run one
    after the other."""
    values = {
        "ratings": {str(m): s for m, s in ratings.items()},
        "rating_count": len(ratings),
        "ratings_as_of": as_of,
    }
    statement = upsert(TasteProfile).values(user_id=user_id, version=1, **values)
    taken = session.execute(
        statement.on_conflict_do_update(
            index_elements=[TasteProfile.user_id],
            set_=values | {"version": TasteProfile.version + 1, "updated_at": datetime.now(UTC)},
            # Equal is allowed: the embed job rebuilds a profile from the stored ratings.
            where=TasteProfile.ratings_as_of <= statement.excluded.ratings_as_of,
        ).returning(TasteProfile.user_id)
    ).first()
    if taken is None:
        return False
    ids, vectors = catalog_vectors(session)
    # Movies not embedded (not in the catalog, or the job has not reached them) are left out.
    rows = np.flatnonzero(np.isin(ids, list(ratings)))
    stars = np.array([ratings[int(ids[row])] for row in rows])
    profile = taste_vector(list(zip(vectors[rows], stars, strict=True)))
    session.execute(
        update(TasteProfile).where(TasteProfile.user_id == user_id).values(vector=profile)
    )
    session.execute(delete(Recommendation).where(Recommendation.user_id == user_id))
    if profile is None:
        return True
    # Cosine similarity of every movie to each rated movie (vectors have length 1).
    similarity = vectors @ vectors[rows].T
    # A rated movie is predicted from the other rated movies, not from its own rating.
    similarity[rows, np.arange(len(rows))] = 0
    predicted = predicted_stars(similarity, stars)
    percentages = match_percentages(predicted)
    ranks = match_ranks(predicted, vectors @ profile)
    now = datetime.now(UTC)
    session.execute(
        insert(Recommendation),
        [
            {
                "user_id": user_id,
                "tmdb_id": tmdb_id,
                "match_pct": int(pct),
                "rank": int(rank),
                "model_version": MODEL_VERSION,
                "computed_at": now,
            }
            for tmdb_id, pct, rank in zip(ids.tolist(), percentages, ranks, strict=True)
        ],
    )
    return True


def recompute_all(session: Session) -> int:
    """Rebuilds every stored profile, e.g. after the embed job. Returns how many."""
    user_ids = session.scalars(select(TasteProfile.user_id).order_by(TasteProfile.user_id)).all()
    for user_id in user_ids:
        # Read again, locked: the user may have rated a movie since the list was read.
        ratings, as_of = session.execute(
            select(TasteProfile.ratings, TasteProfile.ratings_as_of)
            .where(TasteProfile.user_id == user_id)
            .with_for_update()
        ).one()
        recompute(session, user_id, {int(m): s for m, s in ratings.items()}, as_of)
        session.commit()
    return len(user_ids)
