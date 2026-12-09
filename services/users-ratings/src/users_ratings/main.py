from fastapi import FastAPI
from pydantic import Field, model_validator

from moviepilot_common import Settings, create_base_app, make_engine

from . import auth, my_movies
from .e2e import E2eGoogle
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
    # The end-to-end test stack's fake Google (e2e.py). Never with secure cookies.
    e2e_fakes: bool = False

    @model_validator(mode="after")
    def _fakes_only_in_tests(self):
        if self.e2e_fakes and self.cookie_secure:
            raise ValueError("E2E_FAKES lets anyone sign in: only for the test stack on http")
        return self


def create_app() -> FastAPI:
    settings = UsersRatingsSettings()
    app = create_base_app(
        "users-ratings", make_engine(settings.database_url), [auth.router, my_movies.router]
    )
    app.state.settings = settings
    app.state.google = (
        E2eGoogle() if settings.e2e_fakes else GoogleVerifier.from_google(settings.google_client_id)
    )
    app.state.recommender = RecommenderClient(settings.recommender_url, settings.internal_secret)
    return app
