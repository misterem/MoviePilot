"""search without punctuation

Revision ID: b41c0d7e92af
Revises: fa5631d6f3e7
Create Date: 2026-12-02 12:10:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "b41c0d7e92af"
down_revision = "fa5631d6f3e7"
branch_labels = None
depends_on = None

movies = sa.table("movies", sa.column("tmdb_id", sa.Integer), sa.column("search_text", sa.Text))


def upgrade() -> None:
    """Applies the new punctuation rules to stored movies, so they need no new seed."""
    connection = op.get_bind()
    for tmdb_id, text in connection.execute(sa.select(movies)).all():
        kept = "".join(c for c in text if c not in "'’ʼ`")
        cleaned = " ".join("".join(c if c.isalnum() else " " for c in kept).split())
        if cleaned != text:
            connection.execute(
                movies.update().where(movies.c.tmdb_id == tmdb_id).values(search_text=cleaned)
            )


def downgrade() -> None:
    """The removed punctuation is not kept. Run the seed again to restore it."""
