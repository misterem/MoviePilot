"""Gets scores from OMDB and stores them in catalog, which decides how many calls are allowed."""

from typing import Any

import httpx2

from .omdb import OmdbClient, OmdbDown, OmdbError, OmdbRefused

BATCH = 20
# This many outages in a row mean OMDB is down: stop instead of using up today's calls. A readable
# "no" about one movie does not count, or a few bad movies could stop every run.
MAX_FAILURES = 5


class CatalogError(Exception):
    pass


class CatalogClient:
    def __init__(self, url: str, secret: str, transport: httpx2.BaseTransport | None = None):
        self._client = httpx2.Client(
            base_url=url,
            headers={"Authorization": f"Bearer {secret}"},
            timeout=10,
            transport=transport,
        )

    def reserve(self, limit: int) -> list[dict[str, Any]]:
        return self._call("POST", "/omdb/reservations", {"limit": limit}).json()["movies"]

    def store(self, tmdb_id: int, scores: dict[str, float | int | None]) -> None:
        self._call("PUT", f"/omdb/scores/{tmdb_id}", scores)

    def _call(self, method: str, path: str, body: dict[str, Any]) -> httpx2.Response:
        try:
            response = self._client.request(method, path, json=body)
        except httpx2.TransportError as error:
            raise CatalogError(type(error).__name__) from None
        if not response.is_success:
            raise CatalogError(f"{path} returned status {response.status_code}")
        return response


def run(catalog: CatalogClient, omdb: OmdbClient) -> bool:
    """Works until today's calls or the movies run out. False if it had to stop early."""
    stored = failures_in_a_row = 0
    while movies := catalog.reserve(BATCH):
        for movie in movies:
            try:
                scores = omdb.scores(movie["imdb_id"])
            except OmdbRefused as error:
                print(f"Stopped after {stored} movies. OMDB says: {error}")
                return False
            except OmdbError as error:
                print(f"{movie['imdb_id']} failed: {error}")
                failures_in_a_row = failures_in_a_row + 1 if isinstance(error, OmdbDown) else 0
                if failures_in_a_row == MAX_FAILURES:
                    print(f"Stopped after {stored} movies: OMDB looks down")
                    return False
                continue
            failures_in_a_row = 0
            catalog.store(movie["tmdb_id"], scores)
            stored += 1
        print(f"{stored} stored", flush=True)
    print(f"Done: {stored} movies. Nothing left to fetch, or today's limit is reached")
    return True
