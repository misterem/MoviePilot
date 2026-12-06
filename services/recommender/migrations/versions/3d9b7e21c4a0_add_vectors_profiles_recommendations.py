"""add vectors profiles recommendations

Revision ID: 3d9b7e21c4a0
Revises:
Create Date: 2026-12-06 16:00:00.000000
"""

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "3d9b7e21c4a0"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "movie_vectors",
        sa.Column("tmdb_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("popularity_rank", sa.Integer(), nullable=False),
        sa.Column("text_hash", sa.Text(), nullable=False),
        sa.Column("embedding", pgvector.sqlalchemy.Vector(dim=1024), nullable=False),
        sa.Column("centered", pgvector.sqlalchemy.Vector(dim=1024), nullable=True),
        sa.Column(
            "embedded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("tmdb_id"),
    )
    op.create_table(
        "taste_profiles",
        sa.Column("user_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("ratings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("rating_count", sa.Integer(), nullable=False),
        sa.Column("vector", pgvector.sqlalchemy.Vector(dim=1024), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_table(
        "recommendations",
        sa.Column("user_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("tmdb_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("match_pct", sa.SmallInteger(), nullable=False),
        sa.Column("model_version", sa.Text(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "tmdb_id"),
    )
    op.create_index(
        "recommendations_by_match", "recommendations", ["user_id", "match_pct"], unique=False
    )


def downgrade() -> None:
    op.drop_index("recommendations_by_match", table_name="recommendations")
    op.drop_table("recommendations")
    op.drop_table("taste_profiles")
    op.drop_table("movie_vectors")
