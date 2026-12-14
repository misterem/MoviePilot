"""Calls to the recommender, catalog and users-ratings. The page waits for them, so they give
up quickly."""

import logging
from concurrent.futures import ThreadPoolExecutor

import httpx2

from moviepilot_common import ProblemError, sessions

logger = logging.getLogger(__name__)

TIMEOUT = httpx2.Timeout(2.0, connect=0.5)
# The recommender's answers passed on to the browser as they are.
PASSED_ON = {404: "movie_not_found", 409: "need_more_ratings", 503: "profile_not_ready"}


class RecommenderClient:
    def __init__(self, base_url: str, transport: httpx2.BaseTransport | None = None):
        self._client = httpx2.Client(base_url=base_url, timeout=TIMEOUT, transport=transport)

    def neighbours(self, user_id: int, tmdb_id: int, session_token: str) -> list[dict]:
        """The user's rated movies most like this one: [{tmdb_id, stars, similarity}].

        Asks with the user's own session, so it reads only what the user may read."""
        try:
            response = self._client.get(
                f"/recommendations/{user_id}/movies/{tmdb_id}/neighbours",
                headers={"Cookie": f"{sessions.COOKIE}={session_token}"},
            )
        except httpx2.HTTPError as error:
            logger.warning("recommender failed: %s", type(error).__name__)
            raise _unavailable("recommender") from None
        return self._items(response)

    def rank(
        self,
        user_id: int,
        ids: list[int],
        session_token: str,
        *,
        like: list[int] | None = None,
        limit: int = 10,
        based_on: int = 0,
        method: str | None = None,
    ) -> list[dict]:
        """These movies by the user's match, best first: [{tmdb_id, match_pct, similarity,
        based_on}]. With `like`, only those most like these movies; with `based_on`, each
        comes with that many of the user's rated movies most like it."""
        try:
            response = self._client.post(
                f"/recommendations/{user_id}/rank",
                params={"method": method} if method else None,
                json={"ids": ids, "like": like or [], "limit": limit, "based_on": based_on},
                headers={"Cookie": f"{sessions.COOKIE}={session_token}"},
            )
        except httpx2.HTTPError as error:
            logger.warning("recommender failed: %s", type(error).__name__)
            raise _unavailable("recommender") from None
        return self._items(response)

    @staticmethod
    def _items(response: httpx2.Response) -> list[dict]:
        problem = _problem(response)
        if response.status_code == 422:
            # The agent sent something the recommender does not take, e.g. too many ids.
            raise ProblemError(422, "invalid_request", "The recommender refused this input")
        if response.status_code in PASSED_ON and problem.get("type", "").endswith(
            PASSED_ON[response.status_code]
        ):
            code = PASSED_ON[response.status_code]
            raise ProblemError(
                response.status_code, code, problem.get("title", code), problem.get("detail")
            )
        try:
            response.raise_for_status()
            return response.json()["items"]
        except (httpx2.HTTPError, ValueError, KeyError, TypeError) as error:
            logger.warning("recommender answered badly: %s", type(error).__name__)
            raise _unavailable("recommender") from None


class CatalogClient:
    def __init__(self, base_url: str, transport: httpx2.BaseTransport | None = None):
        self._client = httpx2.Client(base_url=base_url, timeout=TIMEOUT, transport=transport)

    def movie(self, tmdb_id: int) -> dict:
        """The movie's details: title, year, genres, director, cast, overview, ..."""
        response = self._get(f"/movies/{tmdb_id}")
        if response.status_code == 404:
            raise ProblemError(404, "movie_not_found", "No movie with this id")
        return self._json(response)

    def movies(self, ids: list[int]) -> dict[int, dict]:
        """{tmdb_id: details} for those the catalog has. Asked all at the same time (at most a
        few), so this takes as long as the slowest."""
        with ThreadPoolExecutor(max_workers=max(len(ids), 1)) as pool:
            answers = list(pool.map(self._movie_or_none, ids))
        return {tmdb_id: movie for tmdb_id, movie in zip(ids, answers, strict=True) if movie}

    def search(self, query: str, limit: int = 5) -> list[dict]:
        """Movies whose title matches, most voted first: [{tmdb_id, title, year, ...}]."""
        response = self._get("/movies", params={"query": query, "page_size": limit})
        return self._field(response, "items")

    def summaries(self, ids: list[int]) -> dict[int, dict]:
        """{tmdb_id: {title, year, poster_path, ...}} in one call, for at most 100 movies."""
        if not ids:
            return {}
        response = self._get("/movies", params={"ids": ids, "page_size": len(ids)})
        return {movie["tmdb_id"]: movie for movie in self._field(response, "items")}

    def ids(self, **filters) -> list[int]:
        """Every movie id that passes the filters (see catalog's GET /movies/ids)."""
        params = {name: value for name, value in filters.items() if value not in (None, [])}
        return self._field(self._get("/movies/ids", params=params), "ids")

    def _movie_or_none(self, tmdb_id: int) -> dict | None:
        try:
            return self.movie(tmdb_id)
        except ProblemError as problem:
            if problem.status != 404:
                raise
            return None

    def _get(self, path: str, **kwargs) -> httpx2.Response:
        try:
            return self._client.get(path, **kwargs)
        except httpx2.HTTPError as error:
            logger.warning("catalog failed: %s", type(error).__name__)
            raise _unavailable("catalog") from None

    def _field(self, response: httpx2.Response, name: str) -> list:
        """One list field of the JSON answer; anything else is the catalog answering badly."""
        value = self._json(response).get(name)
        if not isinstance(value, list):
            logger.warning("catalog answered without %s", name)
            raise _unavailable("catalog")
        return value

    def _json(self, response: httpx2.Response) -> dict:
        try:
            response.raise_for_status()
            return response.json()
        except (httpx2.HTTPError, ValueError) as error:
            logger.warning("catalog answered badly: %s", type(error).__name__)
            raise _unavailable("catalog") from None


class UsersRatingsClient:
    def __init__(self, base_url: str, transport: httpx2.BaseTransport | None = None):
        self._client = httpx2.Client(base_url=base_url, timeout=TIMEOUT, transport=transport)

    def ratings(self, session_token: str) -> dict[int, int]:
        """The signed-in user's ratings, newest first: {tmdb_id: stars}."""
        try:
            response = self._client.get(
                "/me/movies", headers={"Cookie": f"{sessions.COOKIE}={session_token}"}
            )
            response.raise_for_status()
            return {r["tmdb_id"]: r["stars"] for r in response.json()["ratings"]}
        except (httpx2.HTTPError, ValueError, KeyError, TypeError) as error:
            logger.warning("users-ratings failed: %s", type(error).__name__)
            raise ProblemError(
                503, "users_ratings_unavailable", "Your ratings could not be loaded"
            ) from None


def _problem(response: httpx2.Response) -> dict:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _unavailable(service: str) -> ProblemError:
    return ProblemError(503, f"{service}_unavailable", f"The {service} could not be reached")
