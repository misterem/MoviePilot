from datetime import datetime
from typing import Literal, get_args

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, Index, Integer, SmallInteger, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Titan Text Embeddings V2 gives 256, 512 or 1,024 numbers per text; more keeps more detail.
DIMENSIONS = 1024
MODEL_VERSION = "v1-content"
# Ways to score movies, each with its own list. "collaborative" (v2): the stars the user would
# likely give, from a model trained on MovieLens users' ratings; only while the model file is
# there. "predicted": the stars the user would likely give, from the rated movies most like the
# movie. "similarity": the movie's rank in the catalog by likeness to the user's profile. The
# first one available is the default.
Method = Literal["collaborative", "predicted", "similarity"]
METHODS: tuple[Method, ...] = get_args(Method)


class Base(DeclarativeBase):
    pass


class MovieVector(Base):
    """One embedding per catalog movie, made by the embed job (`python -m recommender.embed`)."""

    __tablename__ = "movie_vectors"

    tmdb_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    # 1 is the movie with the most TMDB votes. Onboarding asks about well-known movies first.
    popularity_rank: Mapped[int]
    # sha256 of the text that was embedded, so a new run skips movies whose text is the same.
    text_hash: Mapped[str] = mapped_column(Text)
    # As Titan returned it (length 1).
    embedding = mapped_column(Vector(DIMENSIONS), nullable=False)
    # The embedding minus the catalog's mean, scaled to length 1. Every embedding shares a large
    # common part; without it, what makes each movie different decides the similarity.
    centered = mapped_column(Vector(DIMENSIONS))
    embedded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class TasteProfile(Base):
    __tablename__ = "taste_profiles"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    # All of the user's ratings as users-ratings last sent them, {tmdb_id: stars}, so profiles can
    # be rebuilt after new embeddings without asking users-ratings.
    ratings: Mapped[dict[str, int]] = mapped_column(JSONB)
    rating_count: Mapped[int]
    # When users-ratings read those ratings. A recompute with older ratings is ignored, so calls
    # that arrive out of order cannot bring back an old rating.
    ratings_as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # None until at least one rated movie has an embedding.
    vector = mapped_column(Vector(DIMENSIONS))
    # Goes up by one at each recompute; feature 6 caches explanations per version.
    version: Mapped[int]
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Recommendation(Base):
    """The user's match % for every movie with an embedding, rated ones included, once per
    method. Stored at each recompute, so reading the list or one movie's match is a single
    indexed query (NFR3)."""

    __tablename__ = "recommendations"
    __table_args__ = (Index("recommendations_by_rank", "user_id", "method", "rank"),)

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    # One of METHODS.
    method: Mapped[str] = mapped_column(Text, primary_key=True)
    tmdb_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    match_pct: Mapped[int] = mapped_column(SmallInteger)
    # 1 is the best match. Many movies share a match %, so the list is sorted by this.
    rank: Mapped[int]
    model_version: Mapped[str] = mapped_column(Text)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
