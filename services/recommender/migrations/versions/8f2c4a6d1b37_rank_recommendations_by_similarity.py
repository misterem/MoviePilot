"""Rank recommendations by similarity

Many movies share a match %, so the list is sorted by each movie's rank instead.

Revision ID: 8f2c4a6d1b37
Revises: 3d9b7e21c4a0
Create Date: 2026-12-06

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8f2c4a6d1b37"
down_revision: str | None = "3d9b7e21c4a0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("recommendations", sa.Column("rank", sa.Integer(), nullable=True))
    # Stored lists get a rank from their match %; the next recompute gives the exact one.
    op.execute(
        """
        UPDATE recommendations r SET rank = ranked.rank
        FROM (
            SELECT user_id, tmdb_id,
                   row_number() OVER (PARTITION BY user_id ORDER BY match_pct DESC, tmdb_id) AS rank
            FROM recommendations
        ) ranked
        WHERE r.user_id = ranked.user_id AND r.tmdb_id = ranked.tmdb_id
        """
    )
    op.alter_column("recommendations", "rank", nullable=False)
    op.drop_index("recommendations_by_match", table_name="recommendations")
    op.create_index("recommendations_by_rank", "recommendations", ["user_id", "rank"])


def downgrade() -> None:
    op.drop_index("recommendations_by_rank", table_name="recommendations")
    op.create_index("recommendations_by_match", "recommendations", ["user_id", "match_pct"])
    op.drop_column("recommendations", "rank")
