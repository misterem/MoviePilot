"""add original_language

Revision ID: d4e8b2a6c913
Revises: c7a2f18d3b64
Create Date: 2026-12-14 12:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "d4e8b2a6c913"
down_revision = "c7a2f18d3b64"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Empty for the stored movies: the seed, or python -m catalog.languages, fills it in.
    op.add_column("movies", sa.Column("original_language", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("movies", "original_language")
