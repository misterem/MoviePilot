"""drop rt_score

Revision ID: c7a2f18d3b64
Revises: b41c0d7e92af
Create Date: 2026-12-02 13:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "c7a2f18d3b64"
down_revision = "b41c0d7e92af"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # OMDB no longer sends Rotten Tomatoes scores for most movies.
    op.drop_column("movies", "rt_score")


def downgrade() -> None:
    op.add_column("movies", sa.Column("rt_score", sa.Integer(), nullable=True))
