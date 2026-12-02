from fastapi import FastAPI
from pydantic import Field

from moviepilot_common import Settings, create_base_app, make_engine

from . import movies, omdb


class CatalogSettings(Settings):
    enricher_secret: str = Field(min_length=1)


def create_app() -> FastAPI:
    settings = CatalogSettings()
    app = create_base_app(
        "catalog", make_engine(settings.database_url), [movies.router, omdb.router]
    )
    app.state.enricher_secret = settings.enricher_secret
    return app
