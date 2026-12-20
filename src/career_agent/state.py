"""Explicit agent state, shared by the tools, the workflow rules and the loop.

Week 13: drafts, recorded approvals and the tool execution log.
Week 14: the goal, the plan and its revisions, observations, match results,
search and failure counters, questions to the user. The workflow rules in
`workflow.py` read this state to make deterministic decisions.
Week 16: saved applications, approval requests, taint (untrusted text with
instructions was seen) and the vacancies tools actually returned.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolEvent:
    """One line of the tool execution log."""

    step: int
    tool: str
    arguments: dict[str, Any]  # as requested by the model
    status: str  # ok | invalid_arguments | permission_denied | precondition_failed | ...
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
class PlanStep:
    title: str
    status: str = "pending"  # pending | in_progress | done | skipped
    reason: str = ""

    def to_dict(self) -> dict[str, str]:
        step = {"title": self.title, "status": self.status}
        if self.reason:
            step["reason"] = self.reason
        return step


@dataclass
class AgentState:
    goal: str = ""
    plan: list[PlanStep] = field(default_factory=list)
    plan_revisions: int = 0  # times the step list itself changed (replanning)
    observations: list[str] = field(default_factory=list)
    # vacancy_id -> {"score", "recommendation", "title"} from analyze_match
    matches: dict[int, dict[str, Any]] = field(default_factory=dict)
    empty_searches: int = 0
    consecutive_failures: int = 0
    questions: list[dict[str, str | None]] = field(default_factory=list)
    # signature of a successful call -> its result, to answer duplicate calls
    completed_calls: dict[str, dict[str, Any]] = field(default_factory=dict)

    learning_plans: dict[str, dict[str, Any]] = field(default_factory=dict)
    resumes: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Actions a human has explicitly approved, e.g. "save_application:12".
    # Filled only by the approval step (approval.py), never by the model; an
    # approval is used up by the action it was given for.
    approvals: set[str] = field(default_factory=set)
    approval_requests: list[dict[str, Any]] = field(default_factory=list)
    applications: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Vacancies whose application turned out to be saved already (possibly in an earlier run).
    already_saved: set[int] = field(default_factory=set)
    # Sources of untrusted text that contained instructions (prompt injection).
    taint: list[str] = field(default_factory=list)
    # Vacancy ids that a tool returned in this run (used to check the final answer).
    seen_vacancies: set[int] = field(default_factory=set)
    log: list[ToolEvent] = field(default_factory=list)

    def next_id(self, prefix: str, existing: dict[str, Any]) -> str:
        return f"{prefix}-{len(existing) + 1}"

    def summary(self) -> dict[str, Any]:
        """Compact, JSON-serialisable view (for the CLI and, later, the trace)."""
        return {
            "goal": self.goal,
            "plan": [s.to_dict() for s in self.plan],
            "plan_revisions": self.plan_revisions,
            "observations": self.observations,
            "matches": self.matches,
            "empty_searches": self.empty_searches,
            "questions": self.questions,
            "drafts": list(self.learning_plans) + list(self.resumes),
            "applications": list(self.applications),
            "approval_requests": self.approval_requests,
            "taint": self.taint,
        }

    def snapshot(self) -> dict[str, Any]:
        """Small comparable view; the trace records what changed between two snapshots."""
        return {
            "plan_revisions": self.plan_revisions,
            "plan_status": [s.status for s in self.plan],
            "matches": sorted(self.matches),
            "empty_searches": self.empty_searches,
            "drafts": sorted(self.learning_plans) + sorted(self.resumes),
            "applications": sorted(self.applications),
            "approvals": sorted(self.approvals),
            "taint": list(self.taint),
            "consecutive_failures": self.consecutive_failures,
        }
