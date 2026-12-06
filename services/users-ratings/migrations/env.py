from moviepilot_common.migrations import run_migrations
from users_ratings.models import Base

run_migrations(Base.metadata)
