"""Week 13 tests: draft tools, tool schemas, permissions and the tool-use loop.

Fully offline: the model is a scripted fake that returns prepared tool calls.
"""

from __future__ import annotations

import json

import pytest

from career_agent import tools as tools_module
from career_agent.agent import AgentLimits, run_agent
from career_agent.cli import run as cli_run
from career_agent.data import load_store
from career_agent.llm import LLMError, LLMResponse, ToolCall
from career_agent.permissions import (
    PERMISSIONS,
    Permission,
    ToolPolicy,
    check_permission,
)
from career_agent.registry import REGISTRY, permission_table, tool_schemas
from career_agent.state import AgentState, PlanStep
from career_agent.tools import ARG_MODELS, TOOL_FUNCTIONS, run_tool


@pytest.fixture(scope="module")
def store():
    return load_store()


@pytest.fixture
def state():
    return AgentState()


# ------------------------------------------------------------ fake model

def tool_turn(*calls: tuple[str, dict], text: str = "") -> LLMResponse:
    tool_calls = [ToolCall(id=f"toolu_{i}_{name}", name=name, arguments=args) for i, (name, args) in enumerate(calls)]
    raw = [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments} for c in tool_calls]
    return LLMResponse(text=text, tool_calls=tool_calls, stop_reason="tool_use", model="fake",
                       input_tokens=100, output_tokens=20, raw_content=raw)


def final_turn(text: str, stop_reason: str = "end_turn") -> LLMResponse:
    return LLMResponse(text=text, tool_calls=[], stop_reason=stop_reason, model="fake",
                       input_tokens=100, output_tokens=50, raw_content=[{"type": "text", "text": text}])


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


def planned() -> AgentState:
    """A state that already has a plan, so the Week 13 loop tests focus on tool calls.
    Planning itself is tested in test_workflow.py."""
    return AgentState(plan=[PlanStep("Do the task", "in_progress")])


def tool_results(request) -> list[dict]:
    """The tool_result blocks of the last user message the agent sent."""
    return request["messages"][-1]["content"]


# ------------------------------------------------------------ build_learning_plan

def test_learning_plan_schedules_close_skills_back_to_back(store, state):
    plan = run_tool(store, "build_learning_plan", {"skills": ["MySQL", "Tableau"], "days": 10}, state)
    assert [(s["skill"], s["day_from"], s["day_to"]) for s in plan["schedule"]] == [
        ("MySQL", 1, 3), ("Tableau", 4, 10)]
    assert plan["days_planned"] == 10
    assert plan["plan_id"] == "plan-1"
    assert state.learning_plans["plan-1"] is plan


def test_learning_plan_reports_what_does_not_fit(store, state):
    plan = run_tool(store, "build_learning_plan",
                    {"skills": ["mysql", "Tableau", "SQL", "Kotlin"], "days": 8}, state)
    assert [s["skill"] for s in plan["schedule"]] == ["MySQL"]  # alias normalised
    assert [s["skill"] for s in plan["does_not_fit"]] == ["Tableau"]
    assert plan["already_known"] == ["SQL"]
    assert plan["no_related_skill"] == ["Kotlin"]  # no confirmed skill leads to it


def test_learning_plan_with_nothing_to_schedule_is_not_saved(store, state):
    plan = run_tool(store, "build_learning_plan", {"skills": ["Kotlin"], "days": 30}, state)
    assert plan["plan_id"] is None and "message" in plan
    assert state.learning_plans == {}


@pytest.mark.parametrize("args", [
    {"skills": [], "days": 7},
    {"skills": ["MySQL"], "days": 0},
    {"skills": ["MySQL"], "days": 61},
    {"skills": ["MySQL"], "days": "7"},
    {"skills": "MySQL", "days": 7},
    {"skills": ["MySQL"]},
    {"skills": ["  "], "days": 7},
    {"skills": ["MySQL"], "days": 7, "hours": 2},
])
def test_learning_plan_rejects_bad_arguments(store, state, args):
    assert run_tool(store, "build_learning_plan", args, state)["error"] == "invalid_arguments"
    assert state.learning_plans == {}


def test_learning_plan_rejects_unknown_skill(store, state):
    result = run_tool(store, "build_learning_plan", {"skills": ["Cobol"], "days": 7}, state)
    assert result["error"] == "invalid_arguments" and "Cobol" in result["message"]


# ------------------------------------------------------------ draft_resume

def test_resume_uses_only_confirmed_facts(store, state):
    draft = run_tool(store, "draft_resume", {"vacancy_id": 3}, state)
    assert draft["resume_id"] == "resume-1" and state.resumes["resume-1"] is draft
    assert "Power BI" not in draft["text"]  # claimed but unconfirmed
    assert draft["excluded_unconfirmed"] == ["Power BI"]
    assert draft["missing_for_vacancy"] == ["MySQL", "Tableau"]
    assert "MySQL" not in draft["text"] and "Tableau" not in draft["skills_used"]
    assert set(draft["skills_used"]) <= store.profile.confirmed_skills


def test_resume_puts_vacancy_skills_first(store, state):
    draft = run_tool(store, "draft_resume", {"vacancy_id": 1}, state)
    vacancy = store.vacancies[1]
    relevant = [s for s in vacancy.required_skills + vacancy.nice_to_have if s in store.profile.confirmed_skills]
    assert draft["skills_used"][: len(relevant)] == relevant
    assert vacancy.title in draft["text"] and vacancy.company in draft["text"]


def test_resume_in_russian_has_russian_headings(store, state):
    draft = run_tool(store, "draft_resume", {"vacancy_id": 1, "language": "ru"}, state)
    assert "## Навыки" in draft["text"] and "## Опыт работы" in draft["text"]
    assert "Алматы" in draft["text"]


@pytest.mark.parametrize("args, code", [
    ({"vacancy_id": 999}, "not_found"),
    ({"vacancy_id": "3"}, "invalid_arguments"),
    ({"vacancy_id": 3, "language": "de"}, "invalid_arguments"),
    ({}, "invalid_arguments"),
])
def test_resume_errors(store, state, args, code):
    assert run_tool(store, "draft_resume", args, state)["error"] == code
    assert state.resumes == {}


# ------------------------------------------------------------ registry and schemas

def test_every_tool_is_registered_with_a_schema_and_permission():
    assert set(REGISTRY) == set(TOOL_FUNCTIONS) == set(ARG_MODELS)
    for name in TOOL_FUNCTIONS:
        assert name in PERMISSIONS
    for schema in tool_schemas():
        assert schema["description"]
        assert schema["input_schema"]["type"] == "object"
        assert schema["input_schema"]["additionalProperties"] is False
        assert "title" not in json.dumps(schema["input_schema"])


def test_schema_matches_the_validation_model():
    schema = {s["name"]: s["input_schema"] for s in tool_schemas()}
    search = schema["search_vacancies"]
    assert search["required"] == ["query"]
    assert search["properties"]["level"]["enum"] == ["intern", "junior", "middle", "senior"]
    assert search["properties"]["limit"]["maximum"] == 10
    assert search["properties"]["city"]["type"] == "string"  # optional, no anyOf/null
    plan = schema["build_learning_plan"]
    assert set(plan["required"]) == {"skills", "days"}
    assert plan["properties"]["skills"]["type"] == "array"


def test_read_only_policy_offers_only_read_tools():
    names = {s["name"] for s in tool_schemas(ToolPolicy.read_only())}
    assert names == {"get_profile", "search_vacancies", "analyze_match"}


def test_permission_table_lists_consequential_tool():
    rows = {r["tool"]: r for r in permission_table()}
    assert rows["save_application"]["permission"] == "consequential"
    assert rows["save_application"]["implemented"] == "yes"  # added in Week 16
    assert rows["draft_resume"]["permission"] == "draft"


# ------------------------------------------------------------ permission checks

def test_read_and_draft_tools_are_allowed_by_default(state):
    assert check_permission("get_profile", state).allowed
    assert check_permission("draft_resume", state).allowed


def test_unknown_tool_is_denied_by_default(state):
    decision = check_permission("delete_all_vacancies", state)
    assert not decision.allowed and "default deny" in decision.reason


def test_consequential_tool_needs_recorded_approval(state):
    assert not check_permission("save_application", state, action_key="save_application:12").allowed
    state.approvals.add("save_application:12")
    assert check_permission("save_application", state, action_key="save_application:12").allowed
    # approval is for this exact action only
    assert not check_permission("save_application", state, action_key="save_application:13").allowed


def test_read_only_run_denies_draft_tool_in_code(store, state, monkeypatch):
    called = []
    monkeypatch.setitem(TOOL_FUNCTIONS, "draft_resume", lambda *a: called.append(a))
    result = run_tool(store, "draft_resume", {"vacancy_id": 1}, state, ToolPolicy.read_only())
    assert result["error"] == "permission_denied"
    assert called == [] and state.resumes == {}


def test_draft_limit_per_run(store, state):
    policy = ToolPolicy(max_drafts=2)
    for _ in range(2):
        assert "resume_id" in run_tool(store, "draft_resume", {"vacancy_id": 1}, state, policy)
    third = run_tool(store, "draft_resume", {"vacancy_id": 1}, state, policy)
    assert third["error"] == "permission_denied" and len(state.resumes) == 2


def test_tool_without_permission_entry_never_runs(store, state, monkeypatch):
    called = []
    monkeypatch.setitem(TOOL_FUNCTIONS, "export_profile", lambda *a: called.append(a) or {})
    monkeypatch.setitem(ARG_MODELS, "export_profile", tools_module.GetProfileArgs)
    result = run_tool(store, "export_profile", {}, state)
    assert result["error"] == "permission_denied" and called == []


def test_draft_tools_have_draft_permission():
    assert PERMISSIONS["build_learning_plan"] is Permission.DRAFT
    assert PERMISSIONS["draft_resume"] is Permission.DRAFT


# ------------------------------------------------------------ agent loop

def test_multi_step_run_profile_search_match_resume(store):
    llm = ScriptedLLM(
        tool_turn(("get_profile", {})),
        tool_turn(("search_vacancies", {"query": "junior data analyst", "city": "Almaty"})),
        tool_turn(("analyze_match", {"vacancy_id": 1}), ("analyze_match", {"vacancy_id": 3})),
        tool_turn(("draft_resume", {"vacancy_id": 1})),
        final_turn("Vacancy 1 fits best (score 100). I prepared resume-1."),
    )
    result = run_agent("Find a junior data analyst job in Almaty and prepare a resume", llm, store, state=planned())

    assert result.stop_reason == "completed"
    assert result.answer.startswith("Vacancy 1 fits best")
    assert result.steps == 5 and result.tool_calls == 5
    assert [e.tool for e in result.state.log] == [
        "get_profile", "search_vacancies", "analyze_match", "analyze_match", "draft_resume"]
    assert all(e.status == "ok" for e in result.state.log)
    assert list(result.state.resumes) == ["resume-1"]
    assert result.input_tokens == 500

    # Tools are registered with the model and the real results go back to it.
    assert {t["name"] for t in llm.requests[0]["tools"]} == set(TOOL_FUNCTIONS) | {"update_plan", "ask_user"}
    match_results = tool_results(llm.requests[3])
    assert [r["tool_use_id"] for r in match_results] == ["toolu_0_analyze_match", "toolu_1_analyze_match"]
    assert json.loads(match_results[0]["content"])["score"] == 100
    assert match_results[0]["is_error"] is False


def test_request_without_tools_is_answered_directly(store):
    llm = ScriptedLLM(final_turn("A data analyst usually needs SQL, Excel and Python."))
    result = run_agent("What does a data analyst do?", llm, store)
    assert result.stop_reason == "completed" and result.tool_calls == 0 and result.state.log == []


def test_invalid_arguments_are_returned_to_the_model_and_run_continues(store):
    llm = ScriptedLLM(
        tool_turn(("analyze_match", {"vacancy_id": "one"})),
        tool_turn(("analyze_match", {"vacancy_id": 1})),
        final_turn("Done."),
    )
    result = run_agent("Check vacancy 1", llm, store, state=planned())
    first = tool_results(llm.requests[1])[0]
    assert first["is_error"] is True and json.loads(first["content"])["error"] == "invalid_arguments"
    assert [e.status for e in result.state.log] == ["invalid_arguments", "ok"]
    assert result.stop_reason == "completed"


def test_model_cannot_run_a_denied_tool(store, monkeypatch):
    called = []
    monkeypatch.setitem(TOOL_FUNCTIONS, "draft_resume", lambda *a: called.append(a))
    llm = ScriptedLLM(
        tool_turn(("draft_resume", {"vacancy_id": 1})),  # not offered in read-only mode, asked anyway
        final_turn("I can't create drafts in read-only mode."),
    )
    result = run_agent("Write my resume", llm, store, state=planned(), policy=ToolPolicy.read_only())
    assert "draft_resume" not in {t["name"] for t in llm.requests[0]["tools"]}
    assert called == [] and result.state.resumes == {}
    assert result.state.log[0].status == "permission_denied"


def test_unknown_tool_requested_by_model(store):
    llm = ScriptedLLM(tool_turn(("send_email", {"to": "hr@example.com"})), final_turn("I cannot send email."))
    result = run_agent("Email my CV", llm, store)
    assert result.state.log[0].status == "unknown_tool"  # there is no tool that sends anything
    assert result.stop_reason == "completed"


def test_step_limit_stops_the_run(store):
    llm = ScriptedLLM(*[tool_turn(("get_profile", {})) for _ in range(3)])
    result = run_agent("loop forever", llm, store, state=planned(), limits=AgentLimits(max_steps=3))
    assert result.stop_reason == "max_steps" and result.steps == 3 and len(llm.requests) == 3


def test_tool_call_limit_stops_the_run(store):
    llm = ScriptedLLM(tool_turn(*[("analyze_match", {"vacancy_id": i}) for i in range(1, 6)]))
    result = run_agent("analyze everything", llm, store, state=planned(), limits=AgentLimits(max_tool_calls=3))
    assert result.stop_reason == "max_tool_calls" and result.tool_calls == 3
    assert len(result.state.log) == 3


def test_model_error_stops_with_reason(store):
    llm = ScriptedLLM(tool_turn(("get_profile", {})), LLMError("rate_limit", "rate limited", retryable=True))
    result = run_agent("find a job", llm, store)
    assert result.stop_reason == "llm_error" and "rate_limit" in result.error


def test_truncated_answer_is_reported(store):
    llm = ScriptedLLM(final_turn("partial", stop_reason="max_tokens"))
    assert run_agent("long answer", llm, store).stop_reason == "truncated"


def test_cli_run_prints_answer_and_tool_log(capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # the trace goes to traces/ under the current directory
    llm = ScriptedLLM(
        tool_turn(("update_plan", {"steps": [{"title": "Read the profile", "status": "in_progress"}]}),
                  ("get_profile", {})),
        final_turn("Your profile has 10 confirmed skills."),
    )
    assert cli_run("What do I know?", client=llm) == 0
    out, err = capsys.readouterr()
    assert "10 confirmed skills" in out
    assert "[step 1] get_profile({}) -> ok" in err and "stop=completed" in err
    assert "[in_progress] Read the profile" in err
    assert "outcome=partial" in err and len(list((tmp_path / "traces").glob("run-*.jsonl"))) == 1
    assert cli_run("   ", client=llm) == 2
