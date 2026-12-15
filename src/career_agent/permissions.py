"""Tool permission policy, enforced in code.

The model can *request* any tool, but every call goes through `check_permission`
before the tool runs. Three levels:

- read           reads the mock dataset, changes nothing;
- draft          writes only to the agent state (learning plans, resume drafts);
- consequential  has a lasting effect outside the run (saving an application);
                 runs only if a human approval for exactly this action is recorded.

A tool missing from the table is denied (default deny).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .state import AgentState


class Permission(str, Enum):
    READ = "read"
    DRAFT = "draft"
    CONSEQUENTIAL = "consequential"


PERMISSIONS: dict[str, Permission] = {
    "get_profile": Permission.READ,
    "search_vacancies": Permission.READ,
    "analyze_match": Permission.READ,
    "build_learning_plan": Permission.DRAFT,
    "draft_resume": Permission.DRAFT,
    # Without a recorded human approval for that exact vacancy it can never run.
    "save_application": Permission.CONSEQUENTIAL,
}

# What each tool may touch. Documented in the README; there is no tool with
# network, file-system or shell access.
OPERATIONS: dict[str, str] = {
    "get_profile": "reads the profile; confirmed and unconfirmed skills are separated",
    "search_vacancies": "reads the vacancy list",
    "analyze_match": "reads one vacancy and the skill graph",
    "build_learning_plan": "reads the skill graph; writes a plan to the agent state only",
    "draft_resume": "reads confirmed profile facts; writes a draft to the agent state only",
    "save_application": "appends one application record to the local list (outbox/applications.jsonl); "
                        "needs human approval for that exact vacancy",
}


@dataclass(frozen=True)
class ToolPolicy:
    """Which permission levels a run may use, and how many drafts it may create."""

    allowed: frozenset[Permission] = frozenset(Permission)
    max_drafts: int = 5

    @classmethod
    def read_only(cls) -> "ToolPolicy":
        return cls(allowed=frozenset({Permission.READ}))


DEFAULT_POLICY = ToolPolicy()


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    permission: Permission | None = None


def check_permission(
    tool: str,
    state: AgentState,
    policy: ToolPolicy = DEFAULT_POLICY,
    action_key: str | None = None,
    *,
    require_approval: bool = True,
) -> Decision:
    """Decide whether `tool` may run now. Pure function of the table, policy and state.

    `require_approval=False` checks everything except the approval; the workflow
    rules use it to decide whether it is worth asking the human at all."""
    level = PERMISSIONS.get(tool)
    if level is None:
        return Decision(False, f"{tool!r} has no permission entry (default deny)")
    if level not in policy.allowed:
        return Decision(False, f"{level.value} tools are disabled in this run", level)
    if level is Permission.DRAFT:
        drafts = len(state.learning_plans) + len(state.resumes)
        if drafts >= policy.max_drafts:
            return Decision(False, f"draft limit reached ({policy.max_drafts} per run)", level)
    if level is Permission.CONSEQUENTIAL and require_approval:
        key = action_key or tool
        if key not in state.approvals:
            return Decision(False, f"{key!r} needs explicit human approval, none recorded", level)
    return Decision(True, "allowed", level)
