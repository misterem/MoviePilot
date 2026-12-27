"""Claude on Amazon Bedrock, through the Anthropic SDK's client for the `bedrock-runtime` endpoint.
(New AWS accounts may not use Claude on `bedrock-mantle`, the newer one.) Tests use a fake with the
same `explain` method.

The SDK traces each call with OpenTelemetry, which Langfuse receives as a generation (prompt,
answer, model, tokens; Langfuse prices them). Nothing is sent when tracing is off."""

import logging
import os
from dataclasses import dataclass
from typing import Protocol

import anthropic
from anthropic import AnthropicBedrock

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
        self._client: AnthropicBedrock | None = None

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

    def _get_client(self) -> AnthropicBedrock:
        """Made on first use, so the service starts without AWS credentials (CI, tests)."""
        if self._client is None:
            self._client = bedrock_client(self._region)
        return self._client


def bedrock_client(region: str) -> AnthropicBedrock:
    """One set-up for every Claude call: the Bedrock API key or the AWS credential chain, no
    retries, and the SDK's OpenTelemetry tracing (see OPEN_TELEMETRY)."""
    # Compose passes empty values when .env leaves them out. An empty bearer token or profile
    # would be taken as set.
    for name in ("AWS_BEARER_TOKEN_BEDROCK", "AWS_PROFILE"):
        if not os.environ.get(name):
            os.environ.pop(name, None)
    return AnthropicBedrock(
        aws_region=region,
        timeout=TIMEOUT_SECONDS,
        max_retries=MAX_RETRIES,
        open_telemetry=OPEN_TELEMETRY,
    )


class ChatUnavailable(Exception):
    """Like ExplanationUnavailable, for the agent: Bedrock failed or gave nothing usable."""


class ChatTimeout(ChatUnavailable):
    """Bedrock did not answer within the time given."""


@dataclass
class Reply:
    """Claude's answer as plain data: `content` holds {"type": "text", "text"} and
    {"type": "tool_use", "id", "name", "input"} blocks, as the Messages API sends them."""

    content: list[dict]
    stop_reason: str | None


class Chat(Protocol):
    model: str

    def create(
        self,
        system: str,
        messages: list[dict],
        tools: list[dict],
        tool_choice: dict,
        timeout: float,
    ) -> Reply: ...


class BedrockChat:
    """Claude with tools, for the agent. One try per call, within `timeout` seconds."""

    def __init__(self, model: str, region: str, max_tokens: int = 1024):
        self.model = model
        self._region = region
        self._max_tokens = max_tokens
        self._client: AnthropicBedrock | None = None

    def create(
        self,
        system: str,
        messages: list[dict],
        tools: list[dict],
        tool_choice: dict,
        timeout: float,
    ) -> Reply:
        if self._client is None:
            self._client = bedrock_client(self._region)
        try:
            message = self._client.messages.create(
                model=self.model,
                max_tokens=self._max_tokens,
                system=system,
                messages=messages,
                tools=tools,
                tool_choice=tool_choice,
                timeout=timeout,
            )
        except anthropic.APITimeoutError:
            logger.warning("Bedrock call timed out after %.1f s", timeout)
            raise ChatTimeout("APITimeoutError") from None
        except anthropic.APIError as error:
            logger.warning("Bedrock call failed: %s", type(error).__name__)
            raise ChatUnavailable(type(error).__name__) from None
        except Exception as error:  # Missing credentials, for example.
            logger.warning("Bedrock client failed: %s", type(error).__name__)
            raise ChatUnavailable(type(error).__name__) from None
        if message.stop_reason in ("refusal", "max_tokens"):
            # Cut off, a tool call's input may be incomplete: no answer rather than a wrong one.
            raise ChatUnavailable(f"stop reason {message.stop_reason}")
        content = []
        for block in message.content:
            if block.type == "text":
                content.append({"type": "text", "text": block.text})
            elif block.type == "tool_use":
                content.append(
                    {"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}
                )
        return Reply(content=content, stop_reason=message.stop_reason)
