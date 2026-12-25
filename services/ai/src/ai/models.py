from datetime import date, datetime

from sqlalchemy import Date, DateTime, Integer, Text, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Explanation(Base):
    """A "Why you'll like it" text, cached. A new one is made only when what it is based on
    changes: the movie's text, the rated movies most like it and their stars, the prompt or the
    model. Those are hashed into `grounding_key`."""

    __tablename__ = "explanations"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    tmdb_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    # sha256 of the model and the whole prompt (see prompt.grounding_key).
    grounding_key: Mapped[str] = mapped_column(Text, primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    # The rated movies it is based on, most alike first.
    based_on: Mapped[list[int]] = mapped_column(ARRAY(Integer))
    model: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ExplanationUsage(Base):
    """How many new explanations a user asked Claude for in one clock hour, failed ones too.
    One statement adds one and reads the total, so requests at the same time cannot both
    get the last one."""

    __tablename__ = "explanation_usage"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    # The start of the hour.
    hour: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    made: Mapped[int] = mapped_column(Integer)


class AgentUsage(Base):
    """How many "What should I watch?" requests a user made in one clock hour, failed ones
    too. Counted like ExplanationUsage."""

    __tablename__ = "agent_usage"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    # The start of the hour.
    hour: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    made: Mapped[int] = mapped_column(Integer)


class DailyUsage(Base):
    """How many calls that cost money all users made together in one UTC day, failed ones too:
    the site's own spending limit. Counted like ExplanationUsage."""

    __tablename__ = "daily_usage"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    # "asks" or "explanations".
    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    made: Mapped[int] = mapped_column(Integer)
