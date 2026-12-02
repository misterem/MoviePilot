import time
from collections.abc import Iterator
from typing import Any

import httpx2

BASE_URL = "https://api.themoviedb.org/3"
# TMDB serves at most this many pages of 20 movies.
MAX_PAGES = 500
ATTEMPTS = 3


class TmdbError(Exception):
    """TMDB is down, refused the call or sent something unreadable. Never holds the URL: it
    contains the key."""


class TmdbNotFound(TmdbError):
    pass


class TmdbClient:
    def __init__(
        self,
        api_key: str,
        transport: httpx2.BaseTransport | None = None,
        pause_seconds: float = 1,
    ):
        self._client = httpx2.Client(
            base_url=BASE_URL, params={"api_key": api_key}, timeout=10, transport=transport
        )
        self._pause_seconds = pause_seconds

    def most_voted_ids(self) -> Iterator[int]:
        for page in range(1, MAX_PAGES + 1):
            body = self._get(
                "/discover/movie",
                {"sort_by": "vote_count.desc", "include_adult": "false", "page": page},
            )
            results = body.get("results")
            if not isinstance(results, list):
                raise TmdbError("The movie list has no results")
            for result in results:
                if isinstance(result, dict) and isinstance(result.get("id"), int):
                    yield result["id"]
            total_pages = body.get("total_pages")
            if not isinstance(total_pages, int):
                raise TmdbError("The movie list does not say how many pages it has")
            if page >= total_pages:
                return

    def movie(self, tmdb_id: int) -> dict[str, Any]:
        return self._get(f"/movie/{tmdb_id}", {"append_to_response": "credits"})

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        for attempt in range(1, ATTEMPTS + 1):
            try:
                response = self._client.get(path, params=params)
                if response.status_code == 404:
                    raise TmdbNotFound(f"{path} does not exist")
                if response.status_code != 429 and response.status_code < 500:
                    return self._read(response, path)
                problem = f"status {response.status_code}"
            except httpx2.RequestError as error:
                problem = type(error).__name__
            if attempt < ATTEMPTS:
                time.sleep(self._pause_seconds * attempt)
        raise TmdbError(f"{path} failed {ATTEMPTS} times: {problem}")

    @staticmethod
    def _read(response: httpx2.Response, path: str) -> dict[str, Any]:
        if response.status_code == 401:
            raise TmdbError("TMDB rejected the key; check TMDB_API_KEY")
        if response.status_code != 200:
            raise TmdbError(f"{path} returned status {response.status_code}")
        try:
            body = response.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise TmdbError(f"{path} returned something that is not a JSON object")
        return body
