"""Gets scores and languages from OMDB and stores them in catalog, which decides how many calls
are allowed."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

import httpx2

from .omdb import OmdbClient, OmdbDown, OmdbError, OmdbRefused

BATCH = 20
# This many outages in a row mean OMDB is down: stop instead of using up today's calls. A readable
# "no" about one movie does not count, or a few bad movies could stop every run.
MAX_FAILURES = 5


# CloudFront (or Caddy, locally) answers these while catalog is not running; no answer at all means
# the site itself is down.
UNREACHABLE_STATUSES = {502, 503, 504}


class CatalogError(Exception):
    def __init__(self, message: str, unreachable: bool = False):
        super().__init__(message)
        self.unreachable = unreachable
        # Movies stored before the error, filled in by enrich().
        self.stored = 0


@dataclass
class Outcome:
    # done: nothing left or today's calls used. stopped: OMDB refused or is down.
    # out_of_time: keep_going() said stop; the rest waits for the next run.
    status: Literal["done", "stopped", "out_of_time"]
    stored: int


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

    def store(self, tmdb_id: int, scores: dict[str, Any]) -> None:
        self._call("PUT", f"/omdb/scores/{tmdb_id}", scores)

    def _call(self, method: str, path: str, body: dict[str, Any]) -> httpx2.Response:
        try:
            response = self._client.request(method, path, json=body)
        except httpx2.RequestError as error:
            raise CatalogError(type(error).__name__, unreachable=True) from None
        if not response.is_success:
            raise CatalogError(
                f"{path} returned status {response.status_code}",
                unreachable=response.status_code in UNREACHABLE_STATUSES,
            )
        return response


def run(catalog: CatalogClient, omdb: OmdbClient) -> bool:
    """Works until today's calls or the movies run out. False if it had to stop early."""
    return enrich(catalog, omdb).status == "done"


def enrich(
    catalog: CatalogClient, omdb: OmdbClient, keep_going: Callable[[], bool] = lambda: True
) -> Outcome:
    """Like run. keep_going is asked before each batch is reserved, so a run with a time limit
    ends between batches and leaves no reserved movie unfetched."""
    outcome = Outcome("done", 0)
    try:
        _work(catalog, omdb, keep_going, outcome)
    except CatalogError as error:
        error.stored = outcome.stored
        raise
    return outcome


def _work(
    catalog: CatalogClient, omdb: OmdbClient, keep_going: Callable[[], bool], outcome: Outcome
) -> None:
    failures_in_a_row = 0
    while True:
        if not keep_going():
            print(f"Out of time after {outcome.stored} movies; the next run continues")
            outcome.status = "out_of_time"
            return
        movies = catalog.reserve(BATCH)
        if not movies:
            break
        for movie in movies:
            try:
                scores = omdb.scores(movie["imdb_id"])
            except OmdbRefused as error:
                print(f"Stopped after {outcome.stored} movies. OMDB says: {error}")
                outcome.status = "stopped"
                return
            except OmdbError as error:
                print(f"{movie['imdb_id']} failed: {error}")
                failures_in_a_row = failures_in_a_row + 1 if isinstance(error, OmdbDown) else 0
                if failures_in_a_row == MAX_FAILURES:
                    print(f"Stopped after {outcome.stored} movies: OMDB looks down")
                    outcome.status = "stopped"
                    return
                continue
            failures_in_a_row = 0
            catalog.store(movie["tmdb_id"], scores)
            outcome.stored += 1
        print(f"{outcome.stored} stored", flush=True)
    print(f"Done: {outcome.stored} movies. Nothing left to fetch, or today's limit is reached")
