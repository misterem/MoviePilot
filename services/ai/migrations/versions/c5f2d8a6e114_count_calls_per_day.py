"""Count calls per day

Asks and new explanations of all users together per UTC day, for the site's spending limit.

Revision ID: c5f2d8a6e114
Revises: b3e7a1c9d542
Create Date: 2026-12-25

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c5f2d8a6e114"
down_revision: str | None = "b3e7a1c9d542"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "daily_usage",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("made", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("day", "kind"),
    )


def downgrade() -> None:
    op.drop_table("daily_usage")
