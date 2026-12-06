from fastapi import FastAPI
from pydantic import Field

from moviepilot_common import Settings, create_base_app, make_engine

from . import profiles, recommendations
from .users_ratings import UsersRatingsClient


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
    return app
