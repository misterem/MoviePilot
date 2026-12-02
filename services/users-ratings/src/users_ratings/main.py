from fastapi import FastAPI

from moviepilot_common import Settings, create_base_app, make_engine


def create_app() -> FastAPI:
    settings = Settings()
    return create_base_app("users-ratings", make_engine(settings.database_url))
