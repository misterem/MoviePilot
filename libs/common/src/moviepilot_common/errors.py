"""RFC 7807 errors: every error response is application/problem+json with a stable `type`."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException
from starlette.routing import Match

logger = logging.getLogger(__name__)

PROBLEM_JSON = "application/problem+json"
# Codes for errors raised by the framework. A status missing here becomes "http_<status>".
HTTP_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
}


class FieldError(BaseModel):
    field: str
    message: str


class Problem(BaseModel):
    type: str
    title: str
    status: int
    detail: str | None = None
    errors: list[FieldError] | None = None


class ProblemError(Exception):
    """Raise this in a service to return a specific problem, e.g. 409 need_more_ratings."""

    def __init__(self, status: int, code: str, title: str, detail: str | None = None):
        super().__init__(title)
        self.status = status
        self.code = code
        self.title = title
        self.detail = detail


def problem_response(
    status: int,
    code: str,
    title: str,
    detail: str | None = None,
    errors: list[FieldError] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    problem = Problem(
        type=f"urn:moviepilot:problem:{code}",
        title=title,
        status=status,
        detail=detail,
        errors=errors,
    )
    return JSONResponse(
        problem.model_dump(exclude_none=True),
        status_code=status,
        media_type=PROBLEM_JSON,
        headers=headers,
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ProblemError)
    def on_problem(request: Request, exc: ProblemError):
        return problem_response(exc.status, exc.code, exc.title, exc.detail)

    @app.exception_handler(HTTPException)
    def on_http_error(request: Request, exc: HTTPException):
        code = HTTP_CODES.get(exc.status_code, f"http_{exc.status_code}")
        headers = exc.headers
        allowed = _allowed_methods(request) if exc.status_code == 405 else ""
        if allowed:  # Otherwise Starlette's own header stays.
            headers = (headers or {}) | {"Allow": allowed}
        return problem_response(exc.status_code, code, str(exc.detail), headers=headers)

    @app.exception_handler(RequestValidationError)
    def on_invalid_request(request: Request, exc: RequestValidationError):
        # The submitted value is left out on purpose: it may be a token.
        errors = [
            FieldError(field=".".join(str(part) for part in error["loc"]), message=error["msg"])
            for error in exc.errors()
        ]
        return problem_response(422, "validation_error", "The request is invalid", errors=errors)

    @app.exception_handler(OperationalError)
    def on_database_error(request: Request, exc: OperationalError):
        logger.error("Database error: %s", exc.orig)
        return problem_response(503, "database_unavailable", "The database is unavailable")

    @app.exception_handler(Exception)
    def on_unexpected_error(request: Request, exc: Exception):
        # Starlette logs the traceback after this response is sent.
        return problem_response(500, "internal_error", "Something went wrong")


def _allowed_methods(request: Request) -> str:
    """Starlette names only the first route that matches the path. A path can have several, e.g.
    PUT and DELETE in separate functions, so list the methods of all of them.

    Looks inside included routers through FastAPI's `original_router`, which is not public API;
    routers included with a prefix are not found. Either way the result is empty, and the caller
    keeps Starlette's header. test_errors.py fails if FastAPI changes this."""
    return ", ".join(sorted(_methods(request.app.router.routes, request.scope)))


def _methods(routes, scope) -> set[str]:
    methods: set[str] = set()
    for route in routes:
        match, child_scope = route.matches(scope)
        if match is Match.NONE:
            continue
        # FastAPI keeps an included router as one route; look inside it.
        inner = getattr(route, "original_router", route)
        if hasattr(inner, "routes"):
            methods |= _methods(inner.routes, scope | child_scope)
        else:
            methods.update(getattr(route, "methods", None) or ())
    return methods
