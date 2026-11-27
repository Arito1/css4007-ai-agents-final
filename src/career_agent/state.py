"""Agent state shared by the tools and the orchestrator.

Week 13 keeps only what the tools and the permission check need: the drafts the
agent has produced (learning plans, resume drafts), the recorded human approvals
and the tool execution log. Week 14 extends it with the goal, plan and
observations of the full agent loop.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolEvent:
    """One line of the tool execution log."""

    step: int
    tool: str
    arguments: dict[str, Any]  # validated arguments (raw ones if validation failed)
    status: str  # ok | invalid_arguments | denied | not_found | unknown_tool | error
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "step": self.step,
            "tool": self.tool,
            "arguments": self.arguments,
            "status": self.status,
            "detail": self.detail,
        }


@dataclass
class AgentState:
    learning_plans: dict[str, dict[str, Any]] = field(default_factory=dict)
    resumes: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Actions a human has explicitly approved, e.g. "save_application:12".
    # Filled only by the approval step (Week 15), never by the model.
    approvals: set[str] = field(default_factory=set)
    log: list[ToolEvent] = field(default_factory=list)

    def next_id(self, prefix: str, existing: dict[str, Any]) -> str:
        return f"{prefix}-{len(existing) + 1}"
