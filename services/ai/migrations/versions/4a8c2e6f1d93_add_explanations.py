"""Add explanations

The "Why you'll like it" cache, one row per user, movie and grounding.

Revision ID: 4a8c2e6f1d93
Revises:
Create Date: 2026-12-08

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "4a8c2e6f1d93"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "explanations",
        sa.Column("user_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("tmdb_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("grounding_key", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("based_on", postgresql.ARRAY(sa.Integer()), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("user_id", "tmdb_id", "grounding_key"),
    )
    op.create_index(
        "explanations_by_user_and_time", "explanations", ["user_id", "created_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("explanations_by_user_and_time", table_name="explanations")
    op.drop_table("explanations")
