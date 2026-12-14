"""The agent's tools. Each one calls our services over HTTP, as the signed-in user, and returns
plain JSON for Claude. Their inputs are pydantic models, which give Claude the JSON schema and
check what it sends back."""

import contextvars
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from moviepilot_common import ProblemError

from .clients import CatalogClient, RecommenderClient
from .tracing import Tracer

logger = logging.getLogger(__name__)

# TMDB's movie genres, as the catalog stores them.
Genre = Literal[
    "Action", "Adventure", "Animation", "Comedy", "Crime", "Documentary", "Drama", "Family",
    "Fantasy", "History", "Horror", "Music", "Mystery", "Romance", "Science Fiction",
    "TV Movie", "Thriller", "War", "Western",
]  # fmt: skip
GENRES = set(get_args(Genre))
Year = Field(default=None, ge=1870, le=2100)
TmdbId = Annotated[int, Field(ge=1, le=2**31 - 1)]
Language = Annotated[str, Field(pattern=r"^[a-z]{2}$", description="ISO 639-1, e.g. ja")]
# Tool calls run at the same time; more in one turn are refused.
MAX_CALLS_PER_TURN = 8
OVERVIEW_CHARS = 300
# With each recommended movie, this many of the user's rated movies most like it.
BASED_ON = 3
LIKED_SHOWN, DISLIKED_SHOWN = 12, 5


class ToolInput(BaseModel):
    # A field that does not exist is an error Claude sees, not a filter silently dropped.
    model_config = ConfigDict(extra="forbid")


class SearchMovies(ToolInput):
    """Find movies by title, to get the id of a movie the user names. Most popular first."""

    query: str = Field(min_length=1, max_length=100, description="Words of the title")


class GetTasteProfile(ToolInput):
    """The user's taste: the movies they rated highest and lowest, with their stars."""


class GetRecommendations(ToolInput):
    """Movies the user has not rated that pass the filters, best match for this user first,
    with each movie's facts, match % (1-99) and `based_on`: the user's rated movies most like
    it, with their stars, which its reason can cite. Leave a filter out to not filter on it."""

    genres: list[Genre] = Field(default=[], description="Any of these genres")
    exclude_genres: list[Genre] = Field(default=[], description="None of these genres")
    min_year: int | None = Year
    max_year: int | None = Year
    min_runtime: int | None = Field(default=None, ge=1, le=1000, description="Minutes")
    max_runtime: int | None = Field(default=None, ge=1, le=1000, description="Minutes")
    languages: list[Language] = Field(
        default=[], max_length=10, description="Any of these original languages"
    )
    like: list[TmdbId] = Field(
        default=[],
        max_length=3,
        description="tmdb_ids from search_movies: only movies most like these, by content",
    )
    limit: int = Field(default=10, ge=1, le=15)


class Pick(BaseModel):
    tmdb_id: int = Field(description="From get_recommendations")
    reason: str = Field(description="One or two sentences, to the user as 'you'")


class Answer(BaseModel):
    """The final answer: 3 to 5 picks (fewer only if fewer fit), best first. Ends the task."""

    picks: list[Pick]


TOOLS: dict[str, type[BaseModel]] = {
    "search_movies": SearchMovies,
    "get_taste_profile": GetTasteProfile,
    "get_recommendations": GetRecommendations,
    "answer": Answer,
}


def schema(name: str) -> dict:
    """The tool as the Messages API takes it."""
    model = TOOLS[name]
    input_schema = model.model_json_schema()
    input_schema.pop("title", None)
    description = input_schema.pop("description", "")
    return {"name": name, "description": description, "input_schema": input_schema}


@dataclass
class Tools:
    """One request's tools: the user, their session and ratings, and the movies that
    get_recommendations returned (only those can be picks)."""

    user_id: int
    session_token: str
    ratings: dict[int, int]
    method: str | None
    catalog: CatalogClient
    recommender: RecommenderClient
    tracer: Tracer
    recommended: dict[int, dict] = field(default_factory=dict)
    # Whether get_recommendations answered at least once, even with no movies.
    recommendations_answered: bool = False
    method_used: str | None = None
    # Calls that already answered, as (name, input): a repeat is not run again.
    answered_calls: set[str] = field(default_factory=set)

    def run_all(self, calls: list[dict], timeout: float) -> list[dict]:
        """Runs Claude's tool calls of one turn at the same time, each different call once,
        waiting at most `timeout` seconds in all; returns the tool_result blocks in the same
        order. A call still running then is reported as timed out (its thread ends on its own,
        within the HTTP timeouts). Each runs in a copy of this context, so its trace span is
        inside the request's trace."""
        allowed, refused = calls[:MAX_CALLS_PER_TURN], calls[MAX_CALLS_PER_TURN:]
        pool = ThreadPoolExecutor(max_workers=max(len(allowed), 1))
        futures, this_turn = [], set()
        for call in allowed:
            key = _key(call)
            # Answered before, or the same call earlier in this turn: run once.
            repeat = key in self.answered_calls or key in this_turn
            this_turn.add(key)
            futures.append(
                None if repeat else pool.submit(contextvars.copy_context().run, self._run, call)
            )
        pool.shutdown(wait=False)
        # One deadline for all of them: a call that ends early does not cut the others short.
        deadline = time.monotonic() + timeout
        results = []
        for call, future in zip(allowed, futures, strict=True):
            if future is None:
                results.append(_error(call, "Same call as before: see its result above"))
                continue
            try:
                result = future.result(timeout=max(deadline - time.monotonic(), 0.01))
            except FutureTimeout:
                result = _error(call, "Timed out: there is no time left for this")
            if not result.get("is_error"):
                self.answered_calls.add(_key(call))
            results.append(result)
        return results + [
            _error(call, f"At most {MAX_CALLS_PER_TURN} tool calls in one turn") for call in refused
        ]

    def _run(self, call: dict) -> dict:
        name, given = call["name"], call.get("input") or {}
        with self.tracer.span(name, as_type="tool", input=given) as span:
            try:
                if name not in TOOLS or name == "answer":
                    raise ToolError(f"No tool named {name}")
                args = TOOLS[name].model_validate(given)
                result = getattr(self, name)(args)
                is_error = False
            except ValidationError as error:
                result = {"error": f"Invalid input: {error.errors(include_url=False)}"}
                is_error = True
            except ToolError as error:
                result = {"error": str(error)}
                is_error = True
            except ProblemError as problem:
                result = {"error": f"{problem.title}. {problem.detail or ''}".strip()}
                is_error = True
            except Exception as error:  # A bug or an odd answer: the model can go on.
                logger.exception("tool %s failed", name)
                result = {"error": f"The tool failed ({type(error).__name__})"}
                is_error = True
            span.update(output=result, level="WARNING" if is_error else "DEFAULT")
        if is_error:
            return _error(call, result["error"])
        return {
            "type": "tool_result",
            "tool_use_id": call["id"],
            "content": json.dumps(result, default=str),
        }

    def search_movies(self, args: SearchMovies) -> dict:
        movies = self.catalog.search(args.query)
        return {"movies": [_titled(m) | {"tmdb_id": m["tmdb_id"]} for m in movies]}

    def get_taste_profile(self, _: GetTasteProfile) -> dict:
        by_stars = sorted(self.ratings.items(), key=lambda item: -item[1])  # Stable: newest first.
        liked = [(m, s) for m, s in by_stars if s >= 4][:LIKED_SHOWN]
        disliked = [(m, s) for m, s in reversed(by_stars) if s <= 2][:DISLIKED_SHOWN]
        titles = self.catalog.summaries([m for m, _ in liked + disliked])

        def shown(rated):
            return [_titled(titles[m]) | {"stars": s} for m, s in rated if m in titles]

        return {
            "rating_count": len(self.ratings),
            "liked": shown(liked),
            "disliked": shown(disliked),
        }

    def get_recommendations(self, args: GetRecommendations) -> dict:
        ids = self.catalog.ids(
            genres=args.genres,
            exclude_genres=args.exclude_genres,
            min_year=args.min_year,
            max_year=args.max_year,
            min_runtime=args.min_runtime,
            max_runtime=args.max_runtime,
            languages=args.languages,
        )
        if not ids:
            self.recommendations_answered = True
            return {"movies": [], "note": "No movie passes these filters"}
        ranked = self.recommender.rank(
            self.user_id,
            ids,
            self.session_token,
            like=args.like,
            limit=args.limit,
            based_on=BASED_ON,
            method=self.method,
        )
        details = self.catalog.movies([m["tmdb_id"] for m in ranked])
        rated = {n["tmdb_id"] for m in ranked for n in m.get("based_on", [])}
        titles = self.catalog.summaries(sorted(rated))
        self.recommendations_answered = True
        movies = []
        for match in ranked:
            movie = details.get(match["tmdb_id"])
            if movie is None:
                continue
            self.method_used = match["method"]
            self.recommended[match["tmdb_id"]] = movie | {"match_pct": match["match_pct"]}
            movies.append(
                {"tmdb_id": match["tmdb_id"], "match_pct": match["match_pct"]}
                | _titled(movie)
                | {
                    "runtime": movie.get("runtime"),
                    "genres": movie.get("genres", []),
                    "director": movie.get("director"),
                    "overview": (movie.get("overview") or "")[:OVERVIEW_CHARS],
                    "based_on": [
                        _titled(titles[n["tmdb_id"]]) | {"stars": n["stars"]}
                        for n in match.get("based_on", [])
                        if n["tmdb_id"] in titles
                    ],
                }
            )
        return {"movies": movies}


class ToolError(Exception):
    pass


def _error(call: dict, message: str) -> dict:
    return {
        "type": "tool_result",
        "tool_use_id": call["id"],
        "content": json.dumps({"error": message}),
        "is_error": True,
    }


def _key(call: dict) -> str:
    return json.dumps([call["name"], call.get("input") or {}], sort_keys=True, default=str)


def _titled(movie: dict[str, Any]) -> dict:
    return {"title": movie["title"], "year": movie.get("year")}
