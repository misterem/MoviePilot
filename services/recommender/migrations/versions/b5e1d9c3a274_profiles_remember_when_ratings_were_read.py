"""Profiles remember when their ratings were read

A recompute with older ratings than the stored ones is ignored, so calls that arrive out of
order cannot bring back an old rating.

Revision ID: b5e1d9c3a274
Revises: 8f2c4a6d1b37
Create Date: 2026-12-06

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b5e1d9c3a274"
down_revision: str | None = "8f2c4a6d1b37"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "taste_profiles",
        sa.Column("ratings_as_of", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute("UPDATE taste_profiles SET ratings_as_of = updated_at")
    op.alter_column("taste_profiles", "ratings_as_of", nullable=False)


def downgrade() -> None:
    op.drop_column("taste_profiles", "ratings_as_of")
