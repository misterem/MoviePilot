"""Stores movie embeddings and their centered form."""

import numpy as np
from sqlalchemy import exists, select, text, update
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


# Changes when any movie is embedded again, added, removed or recentered.
_VERSION = text(
    "SELECT count(*), md5(string_agg(text_hash, ',' ORDER BY tmdb_id)),"
    " sum((centered::real[])[1]) FROM movie_vectors WHERE centered IS NOT NULL"
)
_catalog: tuple[tuple, np.ndarray, np.ndarray] | None = None


def catalog_vectors(session: Session) -> tuple[np.ndarray, np.ndarray]:
    """Every centered movie vector, by tmdb_id: (ids, one row per id). Loading them takes about
    a second, so they stay in memory until the embed job changes them."""
    global _catalog
    version = tuple(session.execute(_VERSION).one())
    if _catalog is None or _catalog[0] != version:
        rows = session.execute(
            select(MovieVector.tmdb_id, MovieVector.centered)
            .where(MovieVector.centered.is_not(None))
            .order_by(MovieVector.tmdb_id)
        ).all()
        ids = np.array([tmdb_id for tmdb_id, _ in rows], dtype=np.int64)
        matrix = np.stack([v for _, v in rows]).astype(np.float32) if rows else np.empty((0, 0))
        _catalog = (version, ids, matrix)  # One assignment, so other threads see all or none.
    return _catalog[1], _catalog[2]


def require_embeddings(session: Session) -> None:
    if not session.scalar(select(exists().where(MovieVector.centered.is_not(None)))):
        raise ProblemError(
            503, "embeddings_missing", "Recommendations are not ready", "Run the embed job first"
        )
