"""add imdb_languages and main_language

Revision ID: f1a3d5c7e902
Revises: e5f9c3b7a024
Create Date: 2026-12-15 20:00:00.000000
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f1a3d5c7e902"
down_revision = "e5f9c3b7a024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Empty for the stored movies: the OMDB job fetches them again and fills both in.
    op.add_column("movies", sa.Column("imdb_languages", postgresql.ARRAY(sa.Text()), nullable=True))
    op.add_column("movies", sa.Column("main_language", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("movies", "main_language")
    op.drop_column("movies", "imdb_languages")
