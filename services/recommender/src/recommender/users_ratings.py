"""Asks users-ratings for the signed-in user's answers, so the Rate feed skips them."""

import logging

import httpx2

from moviepilot_common import ProblemError, sessions

logger = logging.getLogger(__name__)

# The Rate page waits for this, so give up quickly.
TIMEOUT = httpx2.Timeout(1.0, connect=0.5)


class UsersRatingsClient:
    def __init__(self, base_url: str, transport: httpx2.BaseTransport | None = None):
        self._client = httpx2.Client(base_url=base_url, timeout=TIMEOUT, transport=transport)

    def answered(self, session_token: str) -> set[int]:
        """Movies the user rated, said they have not seen, or put on the watchlist.

        Uses the user's own session, so it reads exactly what the user may read: no internal
        endpoint that could return anyone's answers."""
        try:
            response = self._client.get(
                "/me/movies", headers={"Cookie": f"{sessions.COOKIE}={session_token}"}
            )
            response.raise_for_status()
            body = response.json()
            return {item["tmdb_id"] for part in body.values() for item in part}
        except (httpx2.HTTPError, ValueError, KeyError, TypeError, AttributeError) as error:
            logger.warning("users-ratings answers failed: %s", type(error).__name__)
            raise ProblemError(
                503, "users_ratings_unavailable", "Your answers could not be loaded"
            ) from None
