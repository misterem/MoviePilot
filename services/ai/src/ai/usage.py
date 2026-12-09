"""Per-user, per-hour counts of calls that cost money (Claude on Bedrock)."""

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .models import AgentUsage, ExplanationUsage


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
