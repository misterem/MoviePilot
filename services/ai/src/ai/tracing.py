"""Traces in Langfuse: one per request, with an observation for each step. The Claude call
inside it is traced by the Anthropic SDK through OpenTelemetry, which Langfuse also receives.
Without keys, nothing is sent.

Langfuse sends in the background, so a slow or unreachable Langfuse never slows or fails a
request."""

import logging
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from typing import Any, Protocol

from langfuse import Langfuse, propagate_attributes

logger = logging.getLogger(__name__)


class Observation(Protocol):
    def update(self, **fields: Any) -> Any: ...


class Tracer(Protocol):
    def trace(
        self, name: str, user_id: int, input: Any, *, as_type: str = "span"
    ) -> AbstractContextManager[Observation]:
        """The request's root: Langfuse shows it as the trace, with the user. `as_type="agent"`
        for the agent."""

    def span(
        self, name: str, *, as_type: str = "span", **fields: Any
    ) -> AbstractContextManager[Observation]:
        """A step inside the current trace, e.g. `as_type="retriever"` for a lookup."""


class _Nothing:
    def update(self, **fields: Any) -> None:
        pass


class NoTracer:
    def trace(self, name: str, user_id: int, input: Any, *, as_type: str = "span"):
        return nullcontext(_Nothing())

    def span(self, name: str, *, as_type: str = "span", **fields: Any):
        return nullcontext(_Nothing())


class LangfuseTracer:
    def __init__(self, public_key: str, secret_key: str, host: str, environment: str):
        self._client = Langfuse(
            public_key=public_key, secret_key=secret_key, base_url=host, environment=environment
        )

    @contextmanager
    def trace(
        self, name: str, user_id: int, input: Any, *, as_type: str = "span"
    ) -> Iterator[Observation]:
        with (
            self._client.start_as_current_observation(
                name=name, as_type=as_type, input=input
            ) as root,
            propagate_attributes(user_id=str(user_id), trace_name=name),
        ):
            yield root

    def span(self, name: str, *, as_type: str = "span", **fields: Any):
        return self._client.start_as_current_observation(name=name, as_type=as_type, **fields)


def make_tracer(public_key: str, secret_key: str, host: str, environment: str) -> Tracer:
    if not (public_key and secret_key):
        logger.info("Langfuse keys not set: tracing is off")
        return NoTracer()
    return LangfuseTracer(public_key, secret_key, host, environment)
