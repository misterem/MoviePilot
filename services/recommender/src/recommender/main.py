import logging
import threading

from fastapi import FastAPI
from pydantic import Field
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from moviepilot_common import Settings, create_base_app, make_engine

from . import profiles, recommendations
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
    # Loading the movie vectors takes about a second; do it now rather than in the first
    # recompute, which users-ratings waits at most a second for.
    threading.Thread(target=_load_vectors, args=(app.state.engine,), daemon=True).start()
    return app


def _load_vectors(engine: Engine) -> None:
    try:
        with Session(engine) as session:
            catalog_vectors(session)
    except Exception as error:  # Only a head start: the first recompute loads them anyway.
        logger.info("movie vectors not loaded at start: %s", type(error).__name__)
