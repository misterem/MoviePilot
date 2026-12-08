""" "Why you'll like it": two sentences grounded in the user's ratings and the movie's text.

Retrieval: the recommender returns the user's rated movies most like this one (by their
embeddings); catalog gives this movie's text and theirs. Generation: Claude on Bedrock.
Cached per user, movie and grounding, so a page view costs a Bedrock call only when what the
explanation is based on has changed."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request
from fastapi.security import APIKeyCookie
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from moviepilot_common import ProblemError, sessions

from .llm import ExplanationUnavailable
from .models import Explanation, ExplanationUsage
from .prompt import PROMPT_VERSION, SYSTEM, as_lines, grounding_key, prompt_facts, user_message

MAX_ID = 2**31 - 1
TRACE_NAME = "why-youll-like-it"

router = APIRouter(prefix="/explanations", tags=["explanations"])
# Documents the cookie in the contract. Missing or wrong is our own 401 problem below.
session_cookie = APIKeyCookie(name=sessions.COOKIE, auto_error=False)


def get_session(request: Request):
    with Session(request.app.state.engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


class ExplanationOut(BaseModel):
    tmdb_id: int
    text: str = Field(description="One sentence per line; the page shows each as a bullet.")
    # The rated movies it is based on, most alike first.
    based_on: list[int]
    # True when it was made earlier for the same grounding.
    cached: bool


@router.get(
    "/{user_id}/{tmdb_id}",
    responses={
        401: {"description": "Not signed in"},
        403: {"description": "Another user's"},
        404: {"description": "No such movie, or it has no embedding"},
        409: {"description": "Fewer than 10 ratings"},
        429: {"description": "Too many new explanations in the last hour"},
        503: {"description": "Bedrock, the recommender or catalog is unavailable"},
    },
)
def explain(
    user_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    tmdb_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    request: Request,
    session: SessionDep,
    token: Annotated[str | None, Depends(session_cookie)],
) -> ExplanationOut:
    """Why the signed-in user may like this movie."""
    state = request.app.state
    signed_in = sessions.read(token, state.settings.jwt_secret) if token else None
    if signed_in is None:
        raise ProblemError(401, "not_signed_in", "Sign in first")
    if signed_in != user_id:
        raise ProblemError(403, "not_your_profile", "You can only see your own explanations")

    # One trace per request. The two lookups are retrievers; the Claude call is traced by the
    # Anthropic SDK as a generation inside it (see llm.py).
    with state.tracer.trace(TRACE_NAME, user_id, {"tmdb_id": tmdb_id}) as trace:
        with state.tracer.span(
            "retrieve-similar-rated-movies", as_type="retriever", input={"tmdb_id": tmdb_id}
        ) as span:
            neighbours = state.recommender.neighbours(user_id, tmdb_id, token)
            span.update(output=neighbours)
        with state.tracer.span(
            "fetch-movie-details",
            as_type="retriever",
            input={"tmdb_id": tmdb_id, "rated": [n["tmdb_id"] for n in neighbours]},
        ) as span:
            # All at the same time: the page is waiting.
            details = state.catalog.movies([tmdb_id, *(n["tmdb_id"] for n in neighbours)])
            if tmdb_id not in details:
                raise ProblemError(404, "movie_not_found", "No movie with this id")
            movie = details.pop(tmdb_id)
            span.update(
                output={
                    "movie": prompt_facts(movie),
                    "rated": [prompt_facts(d, cast=False) for d in details.values()],
                }
            )
        trace.update(input={"tmdb_id": tmdb_id, "title": movie["title"]})
        rated = [n for n in neighbours if n["tmdb_id"] in details]
        if not rated:
            trace.update(level="WARNING", status_message="no rated movie to base it on")
            raise ProblemError(503, "explanation_unavailable", "Nothing to base it on yet")
        message = user_message(movie, [(details[n["tmdb_id"]], n["stars"]) for n in rated])
        based_on = [n["tmdb_id"] for n in rated]
        explainer = state.explainer
        key = grounding_key(explainer.model, message)
        context = {
            "based_on": based_on,
            "model": explainer.model,
            "prompt_version": PROMPT_VERSION,
        }

        stored = session.get(Explanation, (user_id, tmdb_id, key))
        if stored is not None:
            trace.update(output=stored.text, metadata=context | {"cached": True})
            return ExplanationOut(
                tmdb_id=tmdb_id, text=stored.text, based_on=stored.based_on, cached=True
            )

        # Commits, so no database connection is held while Claude writes.
        _count_a_call(session, user_id, state.settings.explanations_per_hour)
        try:
            result = explainer.explain(SYSTEM, message)
        except ExplanationUnavailable as error:
            trace.update(
                level="ERROR",
                status_message=f"Bedrock: {error}",
                metadata=context | {"cached": False},
            )
            raise ProblemError(503, "explanation_unavailable", "No explanation right now") from None
        text = as_lines(result.text)
        if not text:
            trace.update(level="ERROR", status_message="Bedrock: an answer with no text")
            raise ProblemError(503, "explanation_unavailable", "No explanation right now")
        session.execute(
            insert(Explanation)
            .values(
                user_id=user_id,
                tmdb_id=tmdb_id,
                grounding_key=key,
                text=text,
                based_on=based_on,
                model=result.model,
            )
            .on_conflict_do_nothing()
        )
        session.commit()
        trace.update(output=text, metadata=context | {"cached": False})
        return ExplanationOut(tmdb_id=tmdb_id, text=text, based_on=based_on, cached=False)


def _count_a_call(session: Session, user_id: int, per_hour: int) -> None:
    """Caps what one user can spend on Bedrock: counts this call, failed or not, in the user's
    row for this hour. Adding one and reading the total is one statement, so requests at the
    same time each get their own number. Cached explanations do not count."""
    made = session.scalar(
        insert(ExplanationUsage)
        .values(user_id=user_id, hour=func.date_trunc("hour", func.now()), made=1)
        .on_conflict_do_update(
            index_elements=["user_id", "hour"], set_={"made": ExplanationUsage.made + 1}
        )
        .returning(ExplanationUsage.made)
    )
    session.commit()
    if made > per_hour:
        raise ProblemError(
            429,
            "too_many_explanations",
            "Too many new explanations",
            f"At most {per_hour} new explanations an hour. Try again later.",
        )
