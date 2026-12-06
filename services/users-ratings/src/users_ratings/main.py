from fastapi import FastAPI
from pydantic import Field

from moviepilot_common import Settings, create_base_app, make_engine

from . import auth, my_movies
from .google import GoogleVerifier
from .recommender import RecommenderClient


class UsersRatingsSettings(Settings):
    # Empty turns sign-in off, so the service still runs without a Google client.
    google_client_id: str = ""
    jwt_secret: str = Field(min_length=32)
    internal_secret: str = Field(min_length=1)
    recommender_url: str = "http://recommender:8000"
    # Only off for plain http on localhost, where Safari drops Secure cookies.
    cookie_secure: bool = True


def create_app() -> FastAPI:
    settings = UsersRatingsSettings()
    app = create_base_app(
        "users-ratings", make_engine(settings.database_url), [auth.router, my_movies.router]
    )
    app.state.settings = settings
    app.state.google = GoogleVerifier.from_google(settings.google_client_id)
    app.state.recommender = RecommenderClient(settings.recommender_url, settings.internal_secret)
    return app
