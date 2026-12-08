from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, Text, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Explanation(Base):
    """A "Why you'll like it" text, cached. A new one is made only when what it is based on
    changes: the movie's text, the rated movies most like it and their stars, the prompt or the
    model. Those are hashed into `grounding_key`."""

    __tablename__ = "explanations"
    # Counting a user's new explanations in the last hour, for the limit.
    __table_args__ = (Index("explanations_by_user_and_time", "user_id", "created_at"),)

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    tmdb_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    # sha256 of the model and the whole prompt (see prompt.grounding_key).
    grounding_key: Mapped[str] = mapped_column(Text, primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    # The rated movies it is based on, most alike first.
    based_on: Mapped[list[int]] = mapped_column(ARRAY(Integer))
    model: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
