"""Builds a user's taste profile from all their ratings and stores the match % for every movie,
once per method.

users-ratings calls this after each rating change, with all ratings, so a missed call is made up
by the next one. The embed job calls `recompute_all` after new embeddings.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, Request
from pydantic import AwareDatetime, BaseModel, Field, StrictInt
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.orm import Session

from .auth import MAX_ID, UserId, require_internal_secret
from .mf import Model, predict_catalog
from .model_file import available_methods, current_model
from .models import MODEL_VERSION, Method, Recommendation, TasteProfile
from .taste import (
    predicted_percentages,
    predicted_ranks,
    predicted_stars,
    similarity_percentages,
    similarity_ranks,
    taste_vector,
)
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
    """Replaces the user's ratings and profile, and stores a new match % for every movie, once
    per method. Ratings older than the ones already stored are ignored (still 204)."""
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
    model = current_model()
    profile, lists = score_catalog(ids, vectors, ratings, model)
    session.execute(
        update(TasteProfile).where(TasteProfile.user_id == user_id).values(vector=profile)
    )
    session.execute(delete(Recommendation).where(Recommendation.user_id == user_id))
    if profile is None:
        return True
    now = datetime.now(UTC)
    session.execute(
        insert(Recommendation),
        [
            {
                "user_id": user_id,
                "method": method,
                "tmdb_id": tmdb_id,
                "match_pct": int(pct),
                "rank": int(rank),
                "model_version": model.version if method == "collaborative" else MODEL_VERSION,
                "computed_at": now,
            }
            for method, (scores, ranks) in lists.items()
            for tmdb_id, pct, rank in zip(
                ids.tolist(), percentages(method, scores), ranks, strict=True
            )
        ],
    )
    return True


def score_catalog(
    ids: np.ndarray, vectors: np.ndarray, ratings: dict[int, int], model: Model | None
) -> tuple[np.ndarray | None, dict[Method, tuple[np.ndarray, np.ndarray]]]:
    """The user's profile, and for each method a score and a rank (1 = best) for every movie in
    `ids`. The score is predicted stars, or for "similarity" the likeness to the profile. No
    profile (no rated movie has a vector): (None, {}). Without a model, no "collaborative".

    The service's recompute and the training command's holdout comparison both use this."""
    # Movies not embedded (not in the catalog, or the job has not reached them) are left out.
    rows = np.flatnonzero(np.isin(ids, list(ratings)))
    stars = np.array([ratings[int(ids[row])] for row in rows])
    profile = taste_vector(list(zip(vectors[rows], stars, strict=True)))
    if profile is None:
        return None, {}
    # "similarity": how alike each movie is to the profile.
    to_profile = vectors @ profile
    # "predicted": stars predicted from the rated movies most like it.
    predicted = _predict(vectors, rows, stars)
    lists: dict[Method, tuple[np.ndarray, np.ndarray]] = {}
    if model is not None:
        # "collaborative": stars predicted by the v2 model from all the user's ratings; movies it
        # knows too little about keep their "predicted" stars.
        collaborative = predict_catalog(model, ids, ratings, fallback=predicted)
        lists["collaborative"] = (collaborative, predicted_ranks(collaborative, to_profile))
    lists["predicted"] = (predicted, predicted_ranks(predicted, to_profile))
    lists["similarity"] = (to_profile, similarity_ranks(to_profile))
    return profile, lists


def percentages(method: Method, scores: np.ndarray) -> np.ndarray:
    """Match % from a method's scores."""
    if method == "similarity":
        return similarity_percentages(scores)
    return predicted_percentages(scores)


# Movies predicted at a time. All at once, a user who rated thousands of movies would need a
# catalog-by-rated similarity matrix, and its copies, of hundreds of MB.
CHUNK = 500


def _predict(vectors: np.ndarray, rows: np.ndarray, stars: np.ndarray) -> np.ndarray:
    """Predicted stars for every movie; `rows` are the rated movies' rows in `vectors`."""
    rated = vectors[rows]
    predicted = np.empty(len(vectors))
    for start in range(0, len(vectors), CHUNK):
        # Cosine similarity of each movie to each rated movie (vectors have length 1).
        similarity = vectors[start : start + CHUNK] @ rated.T
        # A rated movie is predicted from the other rated movies, not from its own rating.
        inside = np.flatnonzero((rows >= start) & (rows < start + CHUNK))
        similarity[rows[inside] - start, inside] = 0
        predicted[start : start + CHUNK] = predicted_stars(similarity, stars)
    return predicted


def recompute_all(session: Session, user_ids: Sequence[int] | None = None) -> int:
    """Rebuilds every stored profile, or the given ones, e.g. after the embed job. Returns how
    many."""
    if user_ids is None:
        user_ids = session.scalars(
            select(TasteProfile.user_id).order_by(TasteProfile.user_id)
        ).all()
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


def recompute_missing(session: Session) -> int:
    """Rebuilds the profiles whose stored lists lack a method available now (e.g. stored before
    the method existed, or before the model file arrived), or whose collaborative list came from
    another model. The recommender runs this when it starts. Returns how many."""
    methods = available_methods()
    complete = (
        select(Recommendation.user_id)
        .where(Recommendation.method.in_(methods))
        .group_by(Recommendation.user_id)
        .having(func.count(func.distinct(Recommendation.method)) == len(methods))
    )
    stale = select(Recommendation.user_id).where(Recommendation.method == "collaborative")
    model = current_model()
    if model is not None:
        stale = stale.where(Recommendation.model_version != model.version)
    user_ids = session.scalars(
        select(TasteProfile.user_id)
        .where(
            TasteProfile.vector.is_not(None),
            TasteProfile.user_id.not_in(complete) | TasteProfile.user_id.in_(stale),
        )
        .order_by(TasteProfile.user_id)
    ).all()
    return recompute_all(session, user_ids)
