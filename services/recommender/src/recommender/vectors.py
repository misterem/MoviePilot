"""Stores movie embeddings and their centered form."""

import numpy as np
from sqlalchemy import exists, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from moviepilot_common import ProblemError

from .models import MovieVector
from .taste import center


def save_embedding(
    session: Session, tmdb_id: int, popularity_rank: int, text_hash: str, embedding: list[float]
) -> None:
    """Adds or replaces one movie's embedding. Run `recenter` after a batch."""
    values = {
        "popularity_rank": popularity_rank,
        "text_hash": text_hash,
        "embedding": embedding,
    }
    upsert = insert(MovieVector).values(tmdb_id=tmdb_id, **values)
    session.execute(upsert.on_conflict_do_update(index_elements=[MovieVector.tmdb_id], set_=values))


def recenter(session: Session) -> None:
    """Recomputes every movie's centered vector from the mean of all embeddings."""
    rows = session.execute(select(MovieVector.tmdb_id, MovieVector.embedding)).all()
    if not rows:
        return
    centered = center(np.stack([embedding for _, embedding in rows]))
    session.execute(
        update(MovieVector),
        [
            {"tmdb_id": tmdb_id, "centered": vector}
            for (tmdb_id, _), vector in zip(rows, centered, strict=True)
        ],
    )


def require_embeddings(session: Session) -> None:
    if not session.scalar(select(exists().where(MovieVector.centered.is_not(None)))):
        raise ProblemError(
            503, "embeddings_missing", "Recommendations are not ready", "Run the embed job first"
        )
