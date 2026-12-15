from typing import Any

import httpx2

BASE_URL = "https://www.omdbapi.com"
NOT_FOUND = {"Movie not found!", "Incorrect IMDb ID."}
# What catalog accepts: IMDb's language names, main one first.
MAX_LANGUAGES = 20
MAX_LANGUAGE_LENGTH = 40
NO_LANGUAGE = {"N/A", "None"}


class OmdbError(Exception):
    """This call failed; the movie is tried again later. Never holds the URL: it contains the
    key."""


class OmdbDown(OmdbError):
    """The call failed because of OMDB itself, not because of this movie."""


class OmdbRefused(Exception):
    """OMDB will refuse every call today: the limit is reached, or the key is wrong."""


class OmdbClient:
    def __init__(self, api_key: str, transport: httpx2.BaseTransport | None = None):
        self._client = httpx2.Client(
            base_url=BASE_URL, params={"apikey": api_key}, timeout=10, transport=transport
        )

    def scores(self, imdb_id: str) -> dict[str, Any]:
        """All None if OMDB does not have the movie."""
        try:
            response = self._client.get("/", params={"i": imdb_id})
        except httpx2.RequestError as error:
            raise OmdbDown(type(error).__name__) from None
        try:
            body = response.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise OmdbDown(f"unreadable answer, status {response.status_code}")
        error = str(body.get("Error", ""))
        if response.status_code == 401 or "limit reached" in error:
            raise OmdbRefused(error or "status 401")
        if response.status_code != 200:
            raise OmdbDown(f"status {response.status_code}")
        if body.get("Response") != "True" and error not in NOT_FOUND:
            raise OmdbError(error or "unexpected answer")
        return parse_scores(body)


def parse_scores(body: dict[str, Any]) -> dict[str, Any]:
    """OMDB writes "N/A" or leaves a value out when it does not have it."""
    return {
        "imdb_rating": _number(body.get("imdbRating"), float, 10),
        "metacritic": _number(body.get("Metascore"), int, 100),
        "languages": _languages(body.get("Language")),
    }


def _languages(value: Any) -> list[str]:
    """IMDb's order, the main language first: "Korean, English"."""
    if not isinstance(value, str):
        return []
    names = [name.strip() for name in value.split(",")]
    usable = [
        name
        for name in names
        if name and name not in NO_LANGUAGE and len(name) <= MAX_LANGUAGE_LENGTH
    ]
    return list(dict.fromkeys(usable))[:MAX_LANGUAGES]


def _number(value: Any, kind: type[float] | type[int], highest: int) -> float | int | None:
    try:
        number = kind(str(value))
    except ValueError:
        return None
    return number if 0 <= number <= highest else None
