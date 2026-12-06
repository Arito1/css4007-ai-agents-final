"""Scripted fake model shared by the agent tests (no network, no API key)."""

from __future__ import annotations

import json

from career_agent.llm import LLMResponse, ToolCall


def tool_turn(*calls: tuple[str, dict], text: str = "") -> LLMResponse:
    tool_calls = [ToolCall(id=f"toolu_{i}_{name}", name=name, arguments=args) for i, (name, args) in enumerate(calls)]
    raw = [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments} for c in tool_calls]
    return LLMResponse(text=text, tool_calls=tool_calls, stop_reason="tool_use", model="fake",
                       input_tokens=100, output_tokens=20, raw_content=raw)


def final_turn(text: str, stop_reason: str = "end_turn") -> LLMResponse:
    return LLMResponse(text=text, tool_calls=[], stop_reason=stop_reason, model="fake",
                       input_tokens=100, output_tokens=50, raw_content=[{"type": "text", "text": text}])


def plan(*titles: str, done: int = 0) -> tuple[str, dict]:
    """An update_plan call: the first `done` steps done, the next one in progress."""
    steps = []
    for i, title in enumerate(titles):
        status = "done" if i < done else "in_progress" if i == done else "pending"
        steps.append({"title": title, "status": status})
    return ("update_plan", {"steps": steps})


class ScriptedLLM:
    """Returns prepared responses in order and records what the agent sent."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests: list[dict] = []

    def complete(self, messages, *, system=None, tools=None):
        self.requests.append({"messages": json.loads(json.dumps(messages, default=str)),
                              "system": system, "tools": tools})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def tool_results(request) -> list[dict]:
    """The tool_result blocks of the last user message the agent sent."""
    return request["messages"][-1]["content"]


def result_of(request, index: int = 0) -> dict:
    return json.loads(tool_results(request)[index]["content"])
