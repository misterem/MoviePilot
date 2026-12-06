from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Identity, Integer, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    # Google's stable id for the account. The email can change, so it is not the key.
    google_sub: Mapped[str] = mapped_column(Text, unique=True)
    email: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


def _user_id() -> Mapped[int]:
    return mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)


def _tmdb_id() -> Mapped[int]:
    # Not checked against catalog: a rating must not depend on another service being up.
    return mapped_column(Integer, primary_key=True, autoincrement=False)


def _now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class Rating(Base):
    __tablename__ = "ratings"
    __table_args__ = (CheckConstraint("stars BETWEEN 1 AND 5", name="stars_1_to_5"),)

    user_id: Mapped[int] = _user_id()
    tmdb_id: Mapped[int] = _tmdb_id()
    stars: Mapped[int]
    updated_at: Mapped[datetime] = _now()


class WatchlistEntry(Base):
    __tablename__ = "watchlist"

    user_id: Mapped[int] = _user_id()
    tmdb_id: Mapped[int] = _tmdb_id()
    added_at: Mapped[datetime] = _now()


class NotSeen(Base):
    """A "haven't seen" answer, so the Rate feed does not ask about the movie again."""

    __tablename__ = "not_seen"

    user_id: Mapped[int] = _user_id()
    tmdb_id: Mapped[int] = _tmdb_id()
    answered_at: Mapped[datetime] = _now()
