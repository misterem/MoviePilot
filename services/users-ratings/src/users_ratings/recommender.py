"""Asks the recommender to recompute a profile after a rating changes.

The rating is already saved when this runs. If the call fails, it is only logged: the next
recompute sends all ratings again, so nothing is lost.
"""

import logging

import httpx2

logger = logging.getLogger(__name__)

# httpx limits each phase separately; together they stay within the 2 s the spec allows (NFR7).
# The read limit applies per chunk, and a recompute answer is one small chunk.
TIMEOUT = httpx2.Timeout(connect=0.5, write=0.25, pool=0.25, read=1.0)


class RecommenderClient:
    def __init__(
        self, base_url: str, internal_secret: str, transport: httpx2.BaseTransport | None = None
    ):
        self.timeout = TIMEOUT
        self._client = httpx2.Client(
            base_url=base_url,
            headers={"Authorization": f"Bearer {internal_secret}"},
            timeout=TIMEOUT,
            transport=transport,
        )

    def recompute(self, user_id: int, snapshot: dict) -> bool:
        """Sends `{"ratings": [...], "as_of": "<ISO time>"}`. True if the recommender took it.
        Never raises."""
        try:
            response = self._client.post(f"/profiles/{user_id}/recompute", json=snapshot)
        except httpx2.HTTPError as error:
            logger.warning("recompute failed for user %s: %s", user_id, type(error).__name__)
            return False
        if response.is_error:
            logger.warning("recompute failed for user %s: status %s", user_id, response.status_code)
            return False
        return True
