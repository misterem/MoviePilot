"""Claude on Amazon Bedrock, through the Anthropic SDK's Bedrock client (the `bedrock-mantle`
Messages API). Tests use a fake with the same `explain` method.

The SDK traces each call with OpenTelemetry, which Langfuse receives as a generation (prompt,
answer, model, tokens; Langfuse prices them). Nothing is sent when tracing is off."""

import logging
import os
from dataclasses import dataclass
from typing import Protocol

import anthropic
from anthropic import AnthropicBedrockMantle

logger = logging.getLogger(__name__)

MAX_TOKENS = 300
# The page waits at most 10 s for the whole request, so one try of 4 s. An answer takes about
# 2 s; one that did not come is made again on the next visit.
TIMEOUT_SECONDS = 4
MAX_RETRIES = 0
# The prompt and the answer go into the trace too, so it shows exactly what Claude saw. No trace
# headers are sent to AWS.
OPEN_TELEMETRY = {"traces": {"content_mode": "content"}, "propagation": False}


class ExplanationUnavailable(Exception):
    """Bedrock is down, throttled, refused, timed out, or the credentials are wrong."""


@dataclass
class Generation:
    text: str
    model: str
    input_tokens: int
    output_tokens: int


class Explainer(Protocol):
    model: str

    def explain(self, system: str, user: str) -> Generation: ...


class BedrockExplainer:
    def __init__(self, model: str, region: str):
        self.model = model
        self._region = region
        self._client: AnthropicBedrockMantle | None = None

    def explain(self, system: str, user: str) -> Generation:
        try:
            message = self._get_client().messages.create(
                model=self.model,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": user}],
            )
        except anthropic.APIError as error:
            # The message can name the account; the type is enough to tell outages apart.
            logger.warning("Bedrock call failed: %s", type(error).__name__)
            raise ExplanationUnavailable(type(error).__name__) from None
        except Exception as error:  # Missing credentials, for example.
            logger.warning("Bedrock client failed: %s", type(error).__name__)
            raise ExplanationUnavailable(type(error).__name__) from None
        text = " ".join(b.text for b in message.content if b.type == "text").strip()
        if message.stop_reason == "refusal" or not text:
            raise ExplanationUnavailable(f"no text (stop reason {message.stop_reason})")
        return Generation(
            text=text,
            model=self.model,
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
        )

    def _get_client(self) -> AnthropicBedrockMantle:
        """Made on first use, so the service starts without AWS credentials (CI, tests)."""
        if self._client is None:
            # Compose passes empty values when .env leaves them out. An empty bearer token or
            # profile would be taken as set.
            for name in ("AWS_BEARER_TOKEN_BEDROCK", "AWS_PROFILE"):
                if not os.environ.get(name):
                    os.environ.pop(name, None)
            self._client = AnthropicBedrockMantle(
                aws_region=self._region,
                timeout=TIMEOUT_SECONDS,
                max_retries=MAX_RETRIES,
                open_telemetry=OPEN_TELEMETRY,
            )
        return self._client
