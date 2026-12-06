from moviepilot_common.migrations import run_migrations
from recommender.models import Base

run_migrations(Base.metadata)
