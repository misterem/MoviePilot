from catalog.models import Base
from moviepilot_common.migrations import run_migrations

run_migrations(Base.metadata)
