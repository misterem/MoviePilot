"""Count agent requests per hour

"What should I watch?" requests per user and clock hour, for its limit.

Revision ID: b3e7a1c9d542
Revises: 7d1b5e9c3a20
Create Date: 2026-12-09

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b3e7a1c9d542"
down_revision: str | None = "7d1b5e9c3a20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_usage",
        sa.Column("user_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("hour", sa.DateTime(timezone=True), nullable=False),
        sa.Column("made", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "hour"),
    )


def downgrade() -> None:
    op.drop_table("agent_usage")
