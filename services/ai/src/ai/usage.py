"""Counts of calls that cost money (Claude on Bedrock): per user and clock hour, and for all users
together per UTC day."""

from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from moviepilot_common import ProblemError

from .models import AgentUsage, DailyUsage, ExplanationUsage


def count_a_call(session: Session, table: type[ExplanationUsage | AgentUsage], user_id: int) -> int:
    """Counts one call, failed or not, in the user's row for this clock hour and returns the
    hour's total. Adding one and reading the total is one statement, so requests at the same
    time each get their own number. Commits, so no database connection is held afterwards."""
    made = session.scalar(
        insert(table)
        .values(user_id=user_id, hour=func.date_trunc("hour", func.now()), made=1)
        .on_conflict_do_update(index_elements=["user_id", "hour"], set_={"made": table.made + 1})
        .returning(table.made)
    )
    session.commit()
    return made


def check_daily_limit(
    session: Session, kind: Literal["asks", "explanations"], per_day: int
) -> None:
    """Counts one call of the whole site, the same way, and refuses it over the day's limit. This
    is what caps the bill, however many users there are. Call it after the user's own limit, so
    a request refused by that one does not use up the site's."""
    made = session.scalar(
        insert(DailyUsage)
        .values(day=datetime.now(UTC).date(), kind=kind, made=1)
        .on_conflict_do_update(index_elements=["day", "kind"], set_={"made": DailyUsage.made + 1})
        .returning(DailyUsage.made)
    )
    session.commit()
    if made > per_day:
        raise ProblemError(
            429,
            "daily_limit_reached",
            "The site's limit for today is reached",
            f"At most {per_day} {kind} a day for all users together. Try again tomorrow (UTC).",
        )
