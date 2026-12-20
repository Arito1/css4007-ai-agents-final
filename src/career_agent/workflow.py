"""Week 14: planning, control actions and deterministic workflow rules.

Control actions are tools the model can call, but they are handled by the agent
itself and never touch the dataset:

- update_plan(steps, reason)  creates or revises the step plan in AgentState;
- ask_user(question)          asks the human for missing information.

Workflow rules are conditional decisions made in code, from the state, before a
data tool runs. The model is told about them, but they do not depend on it:

0. the permission policy is checked first, so a denied tool gets no further
   advice (run_tool checks it again: it stays the only execution path);
1. a plan must exist before any data tool runs;
2. an identical successful call is answered from the state, not run again;
3. after MAX_EMPTY_SEARCHES searches with no results, searching is closed;
4. draft_resume needs analyze_match for the same vacancy first, and is refused
   for a poor_fit vacancy;
5. save_application (Week 16) needs a verified resume draft made for the same
   vacancy, and is refused for a vacancy that already has an application, saved
   in this run or an earlier one. Only then is the human asked (approval.py): the user is never asked about an
   action that would fail anyway;
6. after every result the state is updated (observations, matches, counters,
   vacancies seen, taint from untrusted text with instructions).
"""

from __future__ import annotations

import json
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .applications import ApplicationStore, ApplicationStoreError
from .data import DataStore
from .guardrails import verify_resume
from .permissions import DEFAULT_POLICY, ToolPolicy, check_permission
from .registry import clean_schema
from .state import AgentState, PlanStep
from .tools import TOOL_FUNCTIONS

MAX_PLAN_STEPS = 8
MAX_PLAN_REVISIONS = 5
MAX_EMPTY_SEARCHES = 2
MAX_QUESTIONS = 2
MAX_CONSECUTIVE_FAILURES = 3

AskUser = Callable[[str], "str | None"]


# ---------------------------------------------------------------- control actions

class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PlanStepArgs(_Args):
    title: str = Field(min_length=3, max_length=120, description="What this step does.")
    status: Literal["pending", "in_progress", "done", "skipped"] = Field(
        default="pending", description="Step status.")
    # Added in Week 16: the model often explains a single step; rejecting that wasted a call.
    reason: str = Field(default="", max_length=200, description="Optional: why this step was changed or skipped.")


class UpdatePlanArgs(_Args):
    steps: list[PlanStepArgs] = Field(
        min_length=1, max_length=MAX_PLAN_STEPS,
        description="The whole plan in order, with each step's current status.",
    )
    reason: str = Field(default="", max_length=300, description="Why the plan was created or changed.")

    @field_validator("steps")
    @classmethod
    def _one_in_progress(cls, steps: list[PlanStepArgs]) -> list[PlanStepArgs]:
        if sum(s.status == "in_progress" for s in steps) > 1:
            raise ValueError("at most one step can be in_progress")
        return steps


class AskUserArgs(_Args):
    question: str = Field(min_length=5, max_length=300, description="One short, specific question.")


CONTROL_MODELS: dict[str, type[_Args]] = {"update_plan": UpdatePlanArgs, "ask_user": AskUserArgs}

CONTROL_DESCRIPTIONS = {
    "update_plan": (
        "Create or revise your step plan. Call it first, before any other tool, with 2-6 short steps. "
        "Call it again to mark steps done, and to change the steps when a result changes what "
        "should happen (for example, an empty search). Always send the whole plan."
    ),
    "ask_user": (
        "Ask the user one question when information needed for the goal is missing or ambiguous "
        "and no tool can provide it. Do not ask for things the tools can find."
    ),
}


def control_schemas() -> list[dict[str, Any]]:
    return [
        {"name": name, "description": CONTROL_DESCRIPTIONS[name],
         "input_schema": clean_schema(model.model_json_schema())}
        for name, model in CONTROL_MODELS.items()
    ]


def _validate_control(name: str, raw: Any) -> _Args | dict[str, str]:
    if not isinstance(raw, dict):
        return {"error": "invalid_arguments", "message": "arguments must be a JSON object"}
    try:
        return CONTROL_MODELS[name].model_validate(raw)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}" for e in exc.errors()
        )
        return {"error": "invalid_arguments", "message": problems}


def update_plan(state: AgentState, raw: Any) -> dict[str, Any]:
    args = _validate_control("update_plan", raw)
    if isinstance(args, dict):
        return args
    new_titles = [s.title for s in args.steps]
    changed = bool(state.plan) and new_titles != [s.title for s in state.plan]
    if changed and state.plan_revisions >= MAX_PLAN_REVISIONS:
        return {"error": "replan_limit",
                "message": f"the plan was already revised {MAX_PLAN_REVISIONS} times; finish with what you have"}
    if changed:
        state.plan_revisions += 1
    state.plan = [PlanStep(s.title, s.status, s.reason) for s in args.steps]
    return {"ok": True, "plan": [s.to_dict() for s in state.plan], "revision": state.plan_revisions}


def ask_user(state: AgentState, raw: Any, handler: AskUser | None) -> tuple[dict[str, Any], bool]:
    """Returns (tool result, stop). Without a handler (non-interactive run) the run stops."""
    args = _validate_control("ask_user", raw)
    if isinstance(args, dict):
        return args, False
    if len(state.questions) >= MAX_QUESTIONS:
        return {"error": "question_limit",
                "message": f"already asked {MAX_QUESTIONS} questions; continue with what you know or finish"}, False
    answer = handler(args.question) if handler else None
    answer = (answer or "").strip()[:500] or None
    state.questions.append({"question": args.question, "answer": answer})
    if answer is None:
        return {"error": "no_answer", "message": "the user did not answer"}, True
    return {"answer": answer}, False


# ---------------------------------------------------------------- workflow rules

def signature(tool: str, arguments: dict[str, Any]) -> str:
    return tool + ":" + json.dumps(arguments, sort_keys=True, ensure_ascii=False, default=str)


def _vacancy_id(arguments: Any) -> int | None:
    vid = arguments.get("vacancy_id") if isinstance(arguments, dict) else None
    return vid if isinstance(vid, int) and not isinstance(vid, bool) else None


def check_workflow(
    state: AgentState, tool: str, arguments: Any, policy: ToolPolicy = DEFAULT_POLICY,
    store: DataStore | None = None, applications: ApplicationStore | None = None,
) -> dict[str, Any] | None:
    """Return a ready tool result if a rule decides the call, or None to run the tool."""
    if tool not in TOOL_FUNCTIONS:
        return None  # run_tool reports unknown_tool
    # The approval itself is asked for later, only if the call passes every rule here.
    decision = check_permission(tool, state, policy, require_approval=False)
    if not decision.allowed:
        return {"error": "permission_denied", "message": decision.reason}
    if not state.plan:
        return {"error": "plan_required", "message": "call update_plan with your plan before using tools"}
    if isinstance(arguments, dict):
        cached = state.completed_calls.get(signature(tool, arguments))
        if cached is not None:
            return {**cached, "duplicate": True,
                    "duplicate_note": "same call as before: this is the result you already received"}
    if tool == "search_vacancies" and state.empty_searches >= MAX_EMPTY_SEARCHES:
        return {"error": "search_limit",
                "message": f"{state.empty_searches} searches found nothing. Stop searching: tell the user "
                           "what was tried and suggest alternatives."}
    if tool == "draft_resume":
        vid = _vacancy_id(arguments)
        if vid is not None:
            match = state.matches.get(vid)
            if match is None:
                return {"error": "precondition_failed",
                        "message": f"call analyze_match for vacancy {vid} before drafting a resume"}
            if match["recommendation"] == "poor_fit":
                return {"error": "precondition_failed",
                        "message": f"vacancy {vid} is a poor fit (score {match['score']}); a tailored resume "
                                   "would oversell the user. Suggest learning or other vacancies instead."}
    if tool == "save_application":
        return _check_application(state, arguments, store, applications)
    return None


def _check_application(
    state: AgentState, arguments: Any, store: DataStore | None, applications: ApplicationStore | None
) -> dict[str, Any] | None:
    vid = _vacancy_id(arguments)
    resume_id = arguments.get("resume_id") if isinstance(arguments, dict) else None
    if vid is None or not isinstance(resume_id, str):
        return None  # run_tool reports invalid_arguments
    saved = next((a for a in state.applications.values() if a["vacancy_id"] == vid), None)
    if saved is None and applications is not None:
        try:  # the list outlives the run: without this, running the same goal twice saved it twice
            saved = applications.find(vid)
        except ApplicationStoreError as exc:
            return {"error": "tool_failed", "message": str(exc)}
    if saved is not None:
        return {"error": "already_saved",
                "message": f"an application for vacancy {vid} is already saved ({saved.get('application_id')}, "
                           f"{saved.get('saved_at')}). Nothing new was saved; tell the user."}
    resume = state.resumes.get(resume_id)
    if resume is None or resume["vacancy_id"] != vid:
        return {"error": "precondition_failed",
                "message": f"no resume draft {resume_id!r} for vacancy {vid} in this run; "
                           "call analyze_match and draft_resume for this vacancy first"}
    if store is not None:
        problems = verify_resume(resume, store)
        if problems:
            return {"error": "verification_failed", "message": "; ".join(problems)}
    return None


REPLAN_HINT = ("No vacancies found. Revise the plan with update_plan, then broaden the search once "
               "(drop the city, try remote=true or an adjacent role).")


# A human saying "no" is a decision, not a malfunction: it must not push the run towards
# `repeated_failures`, or the user who refused gets no answer at all (Week 17 challenge C04).
# Repeated requests after that are still bounded: `approval_limit` does count as a failure.
DECISIONS = {"approval_denied"}


def observe(state: AgentState, tool: str, arguments: Any, result: dict[str, Any], summary: str) -> dict[str, Any]:
    """Update the state from a tool result. May add a hint for the model to the result."""
    if result.get("error") in DECISIONS:
        state.observations.append(f"{tool} refused: {result['error']}")
        return result
    if "error" in result:
        if result["error"] == "already_saved" and (vid := _vacancy_id(arguments)) is not None:
            state.already_saved.add(vid)  # the answer may truthfully say it is saved
        state.consecutive_failures += 1
        state.observations.append(f"{tool} failed: {result['error']}")
        return result

    state.consecutive_failures = 0
    if not result.get("duplicate") and isinstance(arguments, dict):
        state.completed_calls[signature(tool, arguments)] = result
    if tool == "search_vacancies" and result.get("count") == 0:
        state.empty_searches += 1
        result = {**result, "replan_hint": REPLAN_HINT}
    if tool == "search_vacancies":
        state.seen_vacancies.update(v["id"] for v in result.get("vacancies", []))
    if tool == "analyze_match":
        v = result["vacancy"]
        state.seen_vacancies.add(v["id"])
        state.matches[v["id"]] = {"score": result["score"], "recommendation": result["recommendation"],
                                  "title": v["title"]}
        untrusted = result.get("employer_description_untrusted", {})
        if untrusted.get("injection_suspected") and untrusted["source"] not in state.taint:
            state.taint.append(untrusted["source"])
            state.observations.append(f"possible prompt injection in {untrusted['source']}: "
                                      f"{', '.join(untrusted['flags'])} (treated as data)")
    state.observations.append(f"{tool}: {summary}" if summary else tool)
    return result
