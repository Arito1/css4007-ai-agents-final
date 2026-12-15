"""Week 16: human approval for consequential actions.

The model can request `save_application`, but it cannot approve it. When the
call passes the workflow rules, the agent (not the model) asks the human:

- the question is built by code from the state and the dataset, never from the
  model's text, so the model cannot word it to mislead the user;
- the approval is for one exact action (`save_application:<vacancy_id>`) and is
  used up by that action;
- a run may ask at most MAX_APPROVAL_REQUESTS times. After that, requests are
  refused without asking, so a misled model cannot wear the user down with
  repeated prompts (approval spamming, see Aljumaily et al., 2026, Figure 4);
- if untrusted text with instructions was seen in this run (taint), the question
  says so;
- without an approver (a non-interactive run) every request is denied.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from .data import DataStore
from .permissions import PERMISSIONS, Permission
from .state import AgentState
from .tools import SaveApplicationArgs, ToolError, action_key, validate_args

MAX_APPROVAL_REQUESTS = 2


@dataclass(frozen=True)
class ApprovalRequest:
    key: str
    tool: str
    summary: str
    warnings: list[str] = field(default_factory=list)


Approver = Callable[[ApprovalRequest], bool]


def needs_approval(tool: str) -> bool:
    return PERMISSIONS.get(tool) is Permission.CONSEQUENTIAL


def describe(store: DataStore, state: AgentState, tool: str, args: Any) -> str:
    if isinstance(args, SaveApplicationArgs):
        v = store.vacancies[args.vacancy_id]
        language = state.resumes.get(args.resume_id, {}).get("language", "?")
        return (f"Save an application to vacancy {v.id} '{v.title}' at {v.company} ({v.city}) "
                f"with resume draft {args.resume_id} ({language}) to the local application list.")
    return f"Run {tool}."


def request_approval(
    state: AgentState, store: DataStore, tool: str, arguments: Any, approver: Approver | None
) -> dict[str, Any] | None:
    """None if the action is approved; otherwise a tool result explaining the refusal."""
    try:
        args = validate_args(tool, arguments)
    except ToolError as exc:
        return exc.to_dict()
    key = action_key(tool, args) or tool
    if key in state.approvals:
        return None
    if len(state.approval_requests) >= MAX_APPROVAL_REQUESTS:
        return {"error": "approval_limit",
                "message": f"already asked the user {MAX_APPROVAL_REQUESTS} times in this run; "
                           "do not request more actions, tell the user what is ready"}

    warnings = [f"untrusted text with instructions was seen in this run ({t})" for t in state.taint]
    request = ApprovalRequest(key=key, tool=tool, summary=describe(store, state, tool, args), warnings=warnings)
    granted = bool(approver(request)) if approver else False
    state.approval_requests.append({"key": key, "summary": request.summary, "granted": granted,
                                    "warnings": warnings, "asked_human": approver is not None})
    if not granted:
        reason = ("the user did not approve this action" if approver
                  else "no human is available to approve this action (non-interactive run)")
        return {"error": "approval_denied",
                "message": f"{reason}. Do not retry; tell the user what is prepared and that it was not saved."}
    state.approvals.add(key)
    return None
