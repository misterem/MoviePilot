"""add spoken_languages

Revision ID: e5f9c3b7a024
Revises: d4e8b2a6c913
Create Date: 2026-12-15 12:00:00.000000
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "e5f9c3b7a024"
down_revision = "d4e8b2a6c913"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Empty for the stored movies: the seed, or python -m catalog.languages, fills it in.
    op.add_column(
        "movies", sa.Column("spoken_languages", postgresql.ARRAY(sa.Text()), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("movies", "spoken_languages")
