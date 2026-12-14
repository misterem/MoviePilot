from collections.abc import Iterable
from typing import Literal

from fastapi import APIRouter, FastAPI
from pydantic import BaseModel
from sqlalchemy import Engine, text

from .errors import PROBLEM_JSON, Problem, install_error_handlers
from .origin import OriginCheck, origin_secret


class Health(BaseModel):
    status: Literal["ok"]


def create_base_app(name: str, engine: Engine, routers: Iterable[APIRouter] = ()) -> FastAPI:
    """The setup every service shares: health check, problem responses and OpenAPI."""
    app = FastAPI(
        title=f"MoviePilot {name}",
        version="0.1.0",
        responses={
            "default": {
                "description": "Error",
                "content": {PROBLEM_JSON: {"schema": {"$ref": "#/components/schemas/Problem"}}},
            }
        },
    )
    app.state.engine = engine
    install_error_handlers(app)
    _add_problem_schema(app)

    @app.get("/health", tags=["health"])
    def health() -> Health:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return Health(status="ok")

    for router in routers:
        app.include_router(router)
    if secret := origin_secret():
        app.add_middleware(OriginCheck, secret=secret)
    return app


def _add_problem_schema(app: FastAPI) -> None:
    """FastAPI only lists models used by a route, so add Problem to the OpenAPI schema."""
    generate = app.openapi

    def openapi() -> dict:
        schema = generate()
        problem = Problem.model_json_schema(ref_template="#/components/schemas/{model}")
        nested = problem.pop("$defs")
        schema.setdefault("components", {}).setdefault("schemas", {}).update(
            nested | {"Problem": problem}
        )
        return schema

    app.openapi = openapi
