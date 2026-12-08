"""Claude on Amazon Bedrock, through the Anthropic SDK's Bedrock client (the `bedrock-mantle`
Messages API). Tests use a fake with the same `explain` method."""

import logging
import os
from dataclasses import dataclass
from typing import Protocol

import anthropic
from anthropic import AnthropicBedrockMantle

logger = logging.getLogger(__name__)

MAX_TOKENS = 300
# The page waits for this, so give up after one retry.
TIMEOUT_SECONDS = 10
# US dollars per million tokens (input, output), for the cost shown in Langfuse.
PRICES = {
    "anthropic.claude-haiku-4-5": (1.0, 5.0),
    "anthropic.claude-sonnet-5": (2.0, 10.0),
    "anthropic.claude-haiku-5-5": (0.1, 0.5),
}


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


def cost(generation: Generation) -> dict[str, float] | None:
    if generation.model not in PRICES:
        return None
    per_input, per_output = PRICES[generation.model]
    spent = {
        "input": generation.input_tokens * per_input / 1e6,
        "output": generation.output_tokens * per_output / 1e6,
    }
    return {key: round(value, 8) for key, value in (spent | {"total": sum(spent.values())}).items()}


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
                aws_region=self._region, timeout=TIMEOUT_SECONDS, max_retries=1
            )
        return self._client
