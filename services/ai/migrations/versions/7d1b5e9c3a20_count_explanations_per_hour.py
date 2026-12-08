"""Count explanations per hour

The per-hour limit counts calls to Claude in a row per user and hour, added to in one
statement, instead of counting cached explanations (which parallel requests could get past).

Revision ID: 7d1b5e9c3a20
Revises: 4a8c2e6f1d93
Create Date: 2026-12-08

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7d1b5e9c3a20"
down_revision: str | None = "4a8c2e6f1d93"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "explanation_usage",
        sa.Column("user_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("hour", sa.DateTime(timezone=True), nullable=False),
        sa.Column("made", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "hour"),
    )
    op.drop_index("explanations_by_user_and_time", table_name="explanations")


def downgrade() -> None:
    op.create_index(
        "explanations_by_user_and_time", "explanations", ["user_id", "created_at"], unique=False
    )
    op.drop_table("explanation_usage")
