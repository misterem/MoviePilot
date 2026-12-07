"""One list per method

Recommendations are stored once per way of scoring ("predicted" and "similarity"), so the user
can switch between them. Stored lists were made by "similarity"; the recommender rebuilds the
missing method when it starts.

Revision ID: c7a3e5f9b812
Revises: b5e1d9c3a274
Create Date: 2026-12-07

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c7a3e5f9b812"
down_revision: str | None = "b5e1d9c3a274"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "recommendations",
        sa.Column("method", sa.Text(), nullable=False, server_default="similarity"),
    )
    op.alter_column("recommendations", "method", server_default=None)
    op.drop_constraint("recommendations_pkey", "recommendations", type_="primary")
    op.create_primary_key(
        "recommendations_pkey", "recommendations", ["user_id", "method", "tmdb_id"]
    )
    op.drop_index("recommendations_by_rank", table_name="recommendations")
    op.create_index("recommendations_by_rank", "recommendations", ["user_id", "method", "rank"])


def downgrade() -> None:
    op.execute("DELETE FROM recommendations WHERE method <> 'similarity'")
    op.drop_index("recommendations_by_rank", table_name="recommendations")
    op.create_index("recommendations_by_rank", "recommendations", ["user_id", "rank"])
    op.drop_constraint("recommendations_pkey", "recommendations", type_="primary")
    op.create_primary_key("recommendations_pkey", "recommendations", ["user_id", "tmdb_id"])
    op.drop_column("recommendations", "method")
