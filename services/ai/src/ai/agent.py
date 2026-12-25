""" "What should I watch?": POST /agent/ask runs the agent (agent_graph.py) for the signed-in
user and returns 3-5 picks with reasons. One Langfuse trace per request."""

import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.security import APIKeyCookie
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from moviepilot_common import ProblemError, sessions

from . import agent_graph
from .agent_graph import AgentTimeout, Context, OffTopic, ToolsFailed
from .agent_tools import Tools
from .llm import ChatUnavailable
from .models import AgentUsage
from .usage import check_daily_limit, count_a_call

RATINGS_NEEDED = 10
TRACE_NAME = "what-should-i-watch"

router = APIRouter(prefix="/agent", tags=["agent"])
session_cookie = APIKeyCookie(name=sessions.COOKIE, auto_error=False)


def get_session(request: Request):
    with Session(request.app.state.engine) as session:
        yield session


class AskIn(BaseModel):
    request: str = Field(min_length=3, max_length=200, examples=["Like Arrival but lighter"])
    method: Literal["collaborative", "predicted", "similarity"] | None = Field(
        default=None, description="The match % method; left out, the recommender's default"
    )


class Pick(BaseModel):
    tmdb_id: int
    title: str
    year: int | None
    runtime: int | None
    poster_path: str | None
    match_pct: int
    reason: str


class AskOut(BaseModel):
    summary: str = Field(description='What the request was taken to mean ("Looking for: ...")')
    picks: list[Pick] = Field(description="Best first; empty if nothing fits")
    method: str | None = Field(description="The match % method used")


@router.post(
    "/ask",
    responses={
        401: {"description": "Not signed in"},
        409: {"description": "Fewer than 10 ratings"},
        422: {"description": "Too short or long, or not about movies"},
        429: {"description": "Too many requests in the last hour, or from all users today"},
        503: {"description": "Bedrock or users-ratings is unavailable"},
        504: {"description": "No answer within the time limit"},
    },
)
def ask(
    body: AskIn,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    token: Annotated[str | None, Depends(session_cookie)],
) -> AskOut:
    """Picks for a request in plain words, e.g. "like Arrival but lighter, under 2 h"."""
    # The time limit covers the whole request, loading the user's ratings too.
    started = time.monotonic()
    state = request.app.state
    user_id = sessions.read(token, state.settings.jwt_secret) if token else None
    if user_id is None:
        raise ProblemError(401, "not_signed_in", "Sign in first")
    ratings = state.users_ratings.ratings(token)
    if len(ratings) < RATINGS_NEEDED:
        more = RATINGS_NEEDED - len(ratings)
        raise ProblemError(
            409,
            "need_more_ratings",
            f"Rate at least {RATINGS_NEEDED} movies first",
            f"Rate {more} more {'movie' if more == 1 else 'movies'} to ask for picks",
        )
    per_hour = state.settings.asks_per_hour
    # Commits, so no database connection is held while the agent runs.
    if count_a_call(session, AgentUsage, user_id) > per_hour:
        raise ProblemError(
            429,
            "too_many_requests",
            "Too many requests",
            f"At most {per_hour} requests an hour. Try again later.",
        )
    check_daily_limit(session, "asks", state.settings.asks_per_day)

    tools = Tools(
        user_id=user_id,
        session_token=token,
        ratings=ratings,
        method=body.method,
        catalog=state.catalog,
        recommender=state.recommender,
        tracer=state.tracer,
    )
    context = Context(
        chat=state.chat,
        tools=tools,
        tracer=state.tracer,
        deadline=started + agent_graph.BUDGET_SECONDS,
    )
    with state.tracer.trace(
        TRACE_NAME, user_id, {"request": body.request}, as_type="agent"
    ) as trace:
        metadata = {"model": state.chat.model, "method": body.method}
        try:
            result = agent_graph.run(body.request, context)
        except AgentTimeout:
            trace.update(level="ERROR", status_message="out of time", metadata=metadata)
            raise ProblemError(
                504, "agent_timeout", "No answer in time", "Try again, or ask more simply."
            ) from None
        except ChatUnavailable as error:
            trace.update(level="ERROR", status_message=f"Bedrock: {error}", metadata=metadata)
            raise ProblemError(503, "agent_unavailable", "No answer right now") from None
        except ToolsFailed:
            trace.update(
                level="ERROR", status_message="the tools' services failed", metadata=metadata
            )
            raise ProblemError(
                503,
                "agent_unavailable",
                "No answer right now",
                "The movies could not be looked up. Try again in a moment.",
            ) from None
        except OffTopic:
            trace.update(level="WARNING", status_message="not about movies", metadata=metadata)
            raise ProblemError(
                422,
                "not_a_movie_request",
                "Ask about movies",
                'For example: "something like Arrival but lighter, under 2 h"',
            ) from None
        out = AskOut(
            summary=result["constraints"]["summary"],
            picks=result["picks"],
            method=tools.method_used,
        )
        if result.get("fallback"):
            trace.update(level="WARNING", status_message="no answer in time: best matches given")
        trace.update(
            output=out.model_dump(include={"summary": True, "picks": {"__all__": {"title"}}}),
            metadata=metadata
            | {
                "turns": result.get("turns"),
                "fallback": result.get("fallback", False),
                "seconds": round(time.monotonic() - started, 2),
                "dropped_picks": len(result.get("answer", [])) - len(out.picks),
            },
        )
        return out
