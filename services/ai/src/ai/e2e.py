"""Stand-ins for Claude, for the end-to-end test stack only (compose.e2e.yaml sets E2E_FAKES).
They answer at once and never call Bedrock, so the main flow can be tested in CI without keys."""

import json
import re

from .llm import Generation, Reply

MODEL = "e2e-fake"


class E2eExplainer:
    """A fixed "Why you'll like it", in Claude's <point> format."""

    model = MODEL

    def explain(self, system: str, user: str) -> Generation:
        text = (
            "<point>A stand-in reason from the end-to-end test.</point>"
            "<point>On the real site, Claude writes this from your ratings.</point>"
        )
        return Generation(text=text, model=MODEL, input_tokens=0, output_tokens=0)


class E2eChat:
    """The agent's Claude, scripted: set_constraints with the request as summary, then
    get_recommendations with no filters, then answer with the first 3 movies it returned."""

    model = MODEL

    def create(
        self,
        system: str,
        messages: list[dict],
        tools: list[dict],
        tool_choice: dict,
        timeout: float,
    ) -> Reply:
        if tool_choice.get("name") == "set_constraints":
            return _call("set_constraints", {"summary": _text(messages[0]["content"])})
        found = _recommended(messages)
        if found is None and tool_choice.get("name") != "answer":
            return _call("get_recommendations", {})
        picks = [
            {"tmdb_id": m["tmdb_id"], "reason": "A stand-in reason from the end-to-end test."}
            for m in (found or [])[:3]
        ]
        return _call("answer", {"picks": picks})


def _call(name: str, arguments: dict) -> Reply:
    block = {"type": "tool_use", "id": f"e2e-{name}", "name": name, "input": arguments}
    return Reply(content=[block], stop_reason="tool_use")


def _text(content: str | list[dict]) -> str:
    """The request, without the tags the agent wraps it in."""
    if not isinstance(content, str):
        content = " ".join(b.get("text", "") for b in content if b.get("type") == "text")
    return " ".join(re.sub(r"</?request>", " ", content).split())


def _recommended(messages: list[dict]) -> list[dict] | None:
    """The movies of the last get_recommendations result, or None if there was none."""
    for message in reversed(messages):
        content = message.get("content")
        if message.get("role") != "user" or not isinstance(content, list):
            continue
        for block in content:
            if block.get("type") != "tool_result":
                continue
            try:
                result = json.loads(block.get("content") or "null")
            except json.JSONDecodeError:
                continue
            if isinstance(result, dict) and "movies" in result:
                return result["movies"]
    return None
