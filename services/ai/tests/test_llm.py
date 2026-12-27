"""The Bedrock client's handling of answers and failures, with the SDK call faked."""

from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from ai.clients import TIMEOUT
from ai.llm import (
    MAX_RETRIES,
    TIMEOUT_SECONDS,
    BedrockChat,
    BedrockExplainer,
    ChatUnavailable,
    ExplanationUnavailable,
)
from ai.main import AiSettings
from ai.tracing import LangfuseTracer, NoTracer, make_tracer

MODEL = AiSettings.model_fields["explain_model"].default


def answer(text: str = "You gave Arrival 5 stars.", stop_reason: str = "end_turn"):
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)],
        stop_reason=stop_reason,
        usage=SimpleNamespace(input_tokens=650, output_tokens=35),
    )


def explainer_answering(result) -> tuple[BedrockExplainer, list[dict]]:
    calls: list[dict] = []

    def create(**kwargs):
        calls.append(kwargs)
        if isinstance(result, Exception):
            raise result
        return result

    explainer = BedrockExplainer(MODEL, "us-east-1")
    explainer._client = SimpleNamespace(messages=SimpleNamespace(create=create))
    return explainer, calls


def test_the_answer_text_and_tokens_are_returned():
    explainer, calls = explainer_answering(answer())
    generation = explainer.explain("system", "user")
    assert generation.text == "You gave Arrival 5 stars."
    assert (generation.input_tokens, generation.output_tokens) == (650, 35)
    assert calls[0]["model"] == MODEL
    assert calls[0]["system"] == "system"
    assert calls[0]["messages"] == [{"role": "user", "content": "user"}]


request = httpx2.Request(
    "POST", f"https://bedrock-runtime.us-east-1.amazonaws.com/model/{MODEL}/invoke"
)


@pytest.mark.parametrize(
    "failure",
    [
        anthropic.APIConnectionError(request=request),
        anthropic.APITimeoutError(request=request),
        anthropic.RateLimitError(
            "slow down", response=httpx2.Response(429, request=request), body=None
        ),
        anthropic.PermissionDeniedError(
            "no", response=httpx2.Response(403, request=request), body=None
        ),
    ],
)
def test_bedrock_failures_become_unavailable(failure):
    explainer, _ = explainer_answering(failure)
    with pytest.raises(ExplanationUnavailable, match=type(failure).__name__):
        explainer.explain("system", "user")


@pytest.mark.parametrize("result", [answer(stop_reason="refusal"), answer(text="  ")])
def test_a_refusal_or_empty_answer_is_unavailable(result):
    explainer, _ = explainer_answering(result)
    with pytest.raises(ExplanationUnavailable):
        explainer.explain("system", "user")


def test_the_client_is_made_on_first_use_so_the_service_starts_without_credentials():
    assert BedrockExplainer(MODEL, "us-east-1")._client is None


@pytest.mark.parametrize("key", ["", "test-token"])
def test_claude_is_called_on_bedrock_runtime_with_the_key_or_else_the_role(monkeypatch, key):
    """A new AWS account may not use Claude on bedrock-mantle, the other endpoint."""
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", key)
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test-id")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test-secret")
    sent = []

    def refuse(request):
        sent.append(request)
        return httpx2.Response(403, json={"message": "no"})

    explainer = BedrockExplainer(MODEL, "us-east-1")
    explainer._client = explainer._get_client().with_options(
        http_client=httpx2.Client(transport=httpx2.MockTransport(refuse))
    )
    with pytest.raises(ExplanationUnavailable, match="PermissionDeniedError"):
        explainer.explain("system", "user")
    assert sent[0].url.host == "bedrock-runtime.us-east-1.amazonaws.com"
    assert "us.anthropic.claude-haiku-4-5" in sent[0].url.path
    signed_by = "Bearer test-token" if key else "AWS4-HMAC-SHA256 Credential=test-id/"
    assert sent[0].headers["Authorization"].startswith(signed_by)


def test_tracing_is_off_without_keys():
    assert isinstance(make_tracer("", "", "https://cloud.langfuse.com", "test"), NoTracer)
    with NoTracer().trace("t", 1, {}) as trace, NoTracer().span("s") as span:
        trace.update(output="x")
        span.update(output="y")


def test_tracing_is_on_with_keys():
    tracer = make_tracer("pk-lf-test", "sk-lf-test", "http://127.0.0.1:9", "test")
    assert isinstance(tracer, LangfuseTracer)


def test_the_sdk_traces_the_prompt_and_answer_and_sends_no_trace_headers_to_aws(monkeypatch):
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", "test-token")
    client = BedrockExplainer(MODEL, "us-east-1")._get_client()
    assert client._open_telemetry["traces"]["content_mode"] == "content"
    assert client._open_telemetry["propagation"] is False


# How long the page waits for an answer (`web/src/api.ts`).
PAGE_WAIT_SECONDS = 10


def test_a_request_ends_before_the_page_stops_waiting(monkeypatch):
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", "test-token")
    client = BedrockExplainer(MODEL, "us-east-1")._get_client()
    assert (client.timeout, client.max_retries) == (TIMEOUT_SECONDS, MAX_RETRIES)
    # The recommender, then catalog (its calls run at the same time), then Bedrock.
    services = 2 * (TIMEOUT.connect + TIMEOUT.read)
    bedrock = TIMEOUT_SECONDS * (1 + MAX_RETRIES)
    assert services + bedrock < PAGE_WAIT_SECONDS


def chat_answering(stop_reason: str, content: list):
    message = SimpleNamespace(content=content, stop_reason=stop_reason)
    chat = BedrockChat(MODEL, "us-east-1")
    chat._client = SimpleNamespace(messages=SimpleNamespace(create=lambda **_: message))
    return chat


def test_the_chat_returns_text_and_tool_calls_as_plain_data():
    content = [
        SimpleNamespace(type="text", text="Looking."),
        SimpleNamespace(type="tool_use", id="t1", name="search_movies", input={"query": "x"}),
    ]
    reply = chat_answering("tool_use", content).create("s", [], [], {"type": "any"}, 5)
    assert reply.content == [
        {"type": "text", "text": "Looking."},
        {"type": "tool_use", "id": "t1", "name": "search_movies", "input": {"query": "x"}},
    ]


@pytest.mark.parametrize("stop_reason", ["max_tokens", "refusal"])
def test_a_cut_off_or_refused_chat_answer_is_no_answer(stop_reason):
    chat = chat_answering(stop_reason, [])
    with pytest.raises(ChatUnavailable):
        chat.create("s", [], [], {"type": "any"}, 5)
