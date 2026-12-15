from datetime import date, datetime

from sqlalchemy import Date, DateTime, Integer, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Movie(Base):
    __tablename__ = "movies"

    tmdb_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    imdb_id: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    # Both titles in lower case, without accents or punctuation: what search looks at.
    search_text: Mapped[str] = mapped_column(Text)
    year: Mapped[int | None]
    runtime: Mapped[int | None]
    genres: Mapped[list[str]] = mapped_column(ARRAY(Text))
    director: Mapped[str | None] = mapped_column(Text)
    cast: Mapped[list[str]] = mapped_column(ARRAY(Text))
    overview: Mapped[str | None] = mapped_column(Text)
    poster_path: Mapped[str | None] = mapped_column(Text)
    # ISO 639-1, e.g. "ja". None until the movie is fetched again after it was added.
    original_language: Mapped[str | None] = mapped_column(Text)
    # ISO 639-1 codes in TMDB's order, which has no main language. None until the movie is
    # fetched again after it was added; [] when TMDB lists none.
    spoken_languages: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    # OMDB's language names in IMDb's order, the main one first. None until the OMDB job has
    # fetched the movie since this was added; [] when OMDB has none.
    imdb_languages: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    # ISO 639-1 code of the first IMDb language; None when unknown. The agent's language filter.
    main_language: Mapped[str | None] = mapped_column(Text)
    tmdb_score: Mapped[float | None]
    tmdb_votes: Mapped[int]
    tmdb_fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    imdb_rating: Mapped[float | None]
    metacritic: Mapped[int | None]
    # Attempted but not fetched: the call failed, or the job stopped. It is tried again later.
    omdb_attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    omdb_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OmdbUsage(Base):
    """OMDB calls reserved per UTC day. A reserved call counts even if it is never made."""

    __tablename__ = "omdb_usage"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    calls: Mapped[int]
