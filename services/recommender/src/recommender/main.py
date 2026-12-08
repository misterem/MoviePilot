import logging
import threading

from fastapi import FastAPI
from pydantic import Field
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from moviepilot_common import Settings, create_base_app, make_engine

from . import profiles, recommendations
from .model_file import current_model
from .profiles import recompute_missing
from .users_ratings import UsersRatingsClient
from .vectors import catalog_vectors

logger = logging.getLogger(__name__)


class RecommenderSettings(Settings):
    # Checks the session cookie that users-ratings issues.
    jwt_secret: str = Field(min_length=32)
    # users-ratings sends it with each recompute call.
    internal_secret: str = Field(min_length=1)
    users_ratings_url: str = "http://users-ratings:8000"


def create_app() -> FastAPI:
    settings = RecommenderSettings()
    app = create_base_app(
        "recommender",
        make_engine(settings.database_url),
        [profiles.router, recommendations.router],
    )
    app.state.settings = settings
    app.state.users_ratings = UsersRatingsClient(settings.users_ratings_url)
    threading.Thread(target=_start_up, args=(app.state.engine,), daemon=True).start()
    return app


def _start_up(engine: Engine) -> None:
    """In the background, so the service answers meanwhile."""
    try:
        with Session(engine) as session:
            # Takes about a second; done now rather than in the first recompute, which
            # users-ratings waits at most a second for.
            catalog_vectors(session)
            current_model()  # Logs whether the v2 model is there.
            # Lists stored before a method existed get it.
            if rebuilt := recompute_missing(session):
                logger.info("rebuilt %d lists missing a method", rebuilt)
    except Exception:  # The next recompute of each user does the same, so the service goes on.
        logger.exception("start-up work failed; lists missing a method wait for a new rating")
