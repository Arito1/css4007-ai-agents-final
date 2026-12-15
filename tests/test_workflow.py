"""Week 14 tests: execution state, planning and replanning, workflow rules,
ask_user and stopping conditions. Offline, with a scripted fake model."""

from __future__ import annotations

import json

import pytest
from fakes import ScriptedLLM, final_turn, plan, result_of, tool_turn

from career_agent.agent import AgentLimits, run_agent
from career_agent.data import load_store
from career_agent.state import AgentState
from career_agent.tools import TOOL_FUNCTIONS
from career_agent.workflow import (
    MAX_EMPTY_SEARCHES,
    MAX_PLAN_REVISIONS,
    MAX_QUESTIONS,
    ask_user,
    update_plan,
)


@pytest.fixture(scope="module")
def store():
    return load_store()


def statuses(result):
    return [(e.tool, e.status) for e in result.state.log]


# ------------------------------------------------------------ update_plan

def test_plan_is_created_and_status_updates_are_not_replans():
    state = AgentState()
    out = update_plan(state, {"steps": [{"title": "Read profile", "status": "in_progress"},
                                        {"title": "Search vacancies"}]})
    assert out["ok"] and [s.status for s in state.plan] == ["in_progress", "pending"]
    update_plan(state, {"steps": [{"title": "Read profile", "status": "done"},
                                  {"title": "Search vacancies", "status": "in_progress"}]})
    assert state.plan_revisions == 0  # same steps, new statuses
    update_plan(state, {"steps": [{"title": "Read profile", "status": "done"},
                                  {"title": "Search remote vacancies", "status": "in_progress"}]})
    assert state.plan_revisions == 1  # the steps changed: a replan


def test_plan_step_may_carry_a_short_reason():
    # Week 16 evaluation finding: Haiku added 'reason' to single steps in 3 of 36 runs.
    state = AgentState()
    out = update_plan(state, {"steps": [{"title": "Search remote vacancies", "status": "in_progress",
                                         "reason": "the Astana search was empty"}]})
    assert out["plan"][0]["reason"] == "the Astana search was empty"
    assert update_plan(state, {"steps": [{"title": "Search", "reason": "x" * 201}]})["error"] == "invalid_arguments"


@pytest.mark.parametrize("args", [
    {"steps": []},
    {"steps": [{"title": "A step", "status": "in_progress"}, {"title": "B step", "status": "in_progress"}]},
    {"steps": [{"title": f"Step {i}"} for i in range(9)]},
    {"steps": [{"title": "Read profile", "status": "maybe"}]},
    {"steps": [{"title": "x"}]},
    {"steps": "read profile"},
    {"steps": [{"title": "Read profile"}], "priority": "high"},
])
def test_invalid_plans_are_rejected_and_plan_is_kept(args):
    state = AgentState()
    update_plan(state, {"steps": [{"title": "Original step"}]})
    assert update_plan(state, args)["error"] == "invalid_arguments"
    assert [s.title for s in state.plan] == ["Original step"]


def test_replan_limit():
    state = AgentState()
    update_plan(state, {"steps": [{"title": "Version 0"}]})
    for i in range(1, MAX_PLAN_REVISIONS + 1):
        assert update_plan(state, {"steps": [{"title": f"Version {i}"}]})["ok"]
    assert update_plan(state, {"steps": [{"title": "One more"}]})["error"] == "replan_limit"


# ------------------------------------------------------------ workflow rules

def test_data_tools_need_a_plan_first(store):
    llm = ScriptedLLM(
        tool_turn(("get_profile", {})),
        tool_turn(plan("Read profile"), ("get_profile", {})),
        final_turn("Done."),
    )
    result = run_agent("What are my skills?", llm, store)
    assert statuses(result) == [("get_profile", "plan_required"), ("update_plan", "ok"), ("get_profile", "ok")]
    assert result.stop_reason == "completed"


def test_resume_needs_analyze_match_for_the_same_vacancy(store):
    llm = ScriptedLLM(
        tool_turn(plan("Resume for vacancy 1"), ("draft_resume", {"vacancy_id": 1})),
        tool_turn(("analyze_match", {"vacancy_id": 1}), ("draft_resume", {"vacancy_id": 1})),
        final_turn("Resume ready."),
    )
    result = run_agent("Resume for vacancy 1", llm, store)
    assert statuses(result)[1] == ("draft_resume", "precondition_failed")
    assert "analyze_match" in result_of(llm.requests[1], 1)["message"]
    assert statuses(result)[3] == ("draft_resume", "ok")
    assert list(result.state.resumes) == ["resume-1"]


def test_no_resume_for_a_poor_fit_vacancy(store):
    llm = ScriptedLLM(
        tool_turn(plan("Check vacancy 4"), ("analyze_match", {"vacancy_id": 4})),
        tool_turn(("draft_resume", {"vacancy_id": 4})),
        final_turn("Vacancy 4 needs Airflow, Spark and Docker; I suggest learning first."),
    )
    result = run_agent("Prepare a resume for vacancy 4", llm, store)
    assert result.state.matches[4]["recommendation"] == "poor_fit"
    refused = result_of(llm.requests[2])
    assert refused["error"] == "precondition_failed" and "poor fit" in refused["message"]
    assert result.state.resumes == {}


def test_duplicate_call_is_answered_from_state(store, monkeypatch):
    llm = ScriptedLLM(
        tool_turn(plan("Resume"), ("analyze_match", {"vacancy_id": 1}), ("draft_resume", {"vacancy_id": 1})),
        tool_turn(("draft_resume", {"vacancy_id": 1})),
        final_turn("Done."),
    )
    result = run_agent("Resume for vacancy 1", llm, store)
    repeated = result_of(llm.requests[2])
    assert repeated["resume_id"] == "resume-1" and repeated["duplicate"] is True
    assert list(result.state.resumes) == ["resume-1"]  # no second draft


def test_tool_crash_becomes_an_error_and_run_continues(store, monkeypatch):
    def broken(*args):
        raise RuntimeError("bug")
    monkeypatch.setitem(TOOL_FUNCTIONS, "analyze_match", broken)
    llm = ScriptedLLM(tool_turn(plan("Check"), ("analyze_match", {"vacancy_id": 1})), final_turn("The tool failed."))
    result = run_agent("Check vacancy 1", llm, store)
    assert statuses(result)[1] == ("analyze_match", "tool_failed")
    assert result.stop_reason == "completed"


# ------------------------------------------------------------ replanning scenario

def test_empty_search_leads_to_replan_and_broader_search(store):
    """Proposal example 2: nothing in Astana -> revise the plan -> search all cities."""
    llm = ScriptedLLM(
        tool_turn(plan("Read profile", "Search in Astana", "Report"), ("get_profile", {})),
        tool_turn(("search_vacancies", {"query": "Python backend intern", "city": "Astana"})),
        tool_turn(plan("Read profile", "Search in Astana", "Search all cities", "Report", done=2)),
        tool_turn(("search_vacancies", {"query": "Python backend intern"})),
        final_turn("Nothing in Astana; the closest is vacancy 6 in Almaty."),
    )
    result = run_agent("Find me a Python backend internship in Astana", llm, store)

    empty = result_of(llm.requests[2])
    assert empty["count"] == 0 and "update_plan" in empty["replan_hint"]
    assert result.state.empty_searches == 1
    assert result.state.plan_revisions == 1
    assert [s.title for s in result.state.plan][2] == "Search all cities"
    assert result_of(llm.requests[4])["vacancies"][0]["id"] == 6
    assert result.stop_reason == "completed"


def test_searching_stops_after_repeated_empty_results(store):
    nothing = {"query": "Python backend intern", "city": "Astana"}
    llm = ScriptedLLM(
        tool_turn(plan("Search"), ("search_vacancies", nothing)),
        tool_turn(("search_vacancies", {"query": "backend intern", "remote": True})),
        tool_turn(("search_vacancies", {"query": "backend intern", "city": "Shymkent"})),
        final_turn("I could not find a matching internship."),
    )
    result = run_agent("Python backend internship in Astana", llm, store)
    assert result.state.empty_searches == MAX_EMPTY_SEARCHES
    blocked = result_of(llm.requests[3])
    assert blocked["error"] == "search_limit"
    assert result.stop_reason == "completed"


def test_learning_branch_when_skills_are_close(store):
    """Proposal example 3: learn_then_apply -> learning plan, no resume."""
    llm = ScriptedLLM(
        tool_turn(plan("Read profile", "Analyze vacancy 3", "Plan learning"), ("get_profile", {})),
        tool_turn(("analyze_match", {"vacancy_id": 3})),
        tool_turn(("build_learning_plan", {"skills": ["MySQL", "Tableau"], "days": 10})),
        tool_turn(plan("Read profile", "Analyze vacancy 3", "Plan learning", done=3)),
        final_turn("Learn MySQL (days 1-3) and Tableau (days 4-10), then apply."),
    )
    result = run_agent("What should I learn for vacancy 3 in 10 days?", llm, store)
    assert result.state.matches[3]["recommendation"] == "learn_then_apply"
    assert list(result.state.learning_plans) == ["plan-1"] and result.state.resumes == {}
    assert all(s.status == "done" for s in result.state.plan)
    assert result.state.observations[-1].startswith("build_learning_plan")


# ------------------------------------------------------------ ask_user

def test_question_is_answered_and_run_continues(store):
    asked = []
    llm = ScriptedLLM(
        tool_turn(("ask_user", {"question": "Which role are you looking for?"})),
        tool_turn(plan("Search data analyst"), ("search_vacancies", {"query": "data analyst"})),
        final_turn("Found data analyst vacancies."),
    )
    result = run_agent("Find me a job", llm, store, ask=lambda q: asked.append(q) or "Data analyst")
    assert asked == ["Which role are you looking for?"]
    assert result_of(llm.requests[1]) == {"answer": "Data analyst"}
    assert result.state.questions == [{"question": "Which role are you looking for?", "answer": "Data analyst"}]
    assert result.stop_reason == "completed"


def test_question_without_a_user_stops_the_run(store):
    llm = ScriptedLLM(tool_turn(("ask_user", {"question": "Which vacancy do you mean?"})))
    result = run_agent("Apply to that one", llm, store)
    assert result.stop_reason == "needs_user_input"
    assert result.answer == "Which vacancy do you mean?"
    assert len(llm.requests) == 1


def test_question_limit():
    state = AgentState()
    for _ in range(MAX_QUESTIONS):
        out, stop = ask_user(state, {"question": "Which city do you prefer?"}, lambda q: "Almaty")
        assert out == {"answer": "Almaty"} and not stop
    out, stop = ask_user(state, {"question": "And which level?"}, lambda q: "junior")
    assert out["error"] == "question_limit" and not stop


# ------------------------------------------------------------ stopping conditions

def test_repeated_failures_stop_the_run(store):
    llm = ScriptedLLM(
        tool_turn(plan("Check"), ("analyze_match", {"vacancy_id": 500})),
        tool_turn(("analyze_match", {"vacancy_id": 501})),
        tool_turn(("analyze_match", {"vacancy_id": 502})),
        final_turn("never reached"),
    )
    result = run_agent("Check vacancies 500-502", llm, store)
    assert result.stop_reason == "repeated_failures"
    assert result.steps == 3 and "3 tool calls failed" in result.error


def test_success_resets_the_failure_counter(store):
    llm = ScriptedLLM(
        tool_turn(plan("Check"), ("analyze_match", {"vacancy_id": 500})),
        tool_turn(("analyze_match", {"vacancy_id": 501})),
        tool_turn(("analyze_match", {"vacancy_id": 1})),
        tool_turn(("analyze_match", {"vacancy_id": 502})),
        final_turn("Done."),
    )
    result = run_agent("Check", llm, store)
    assert result.stop_reason == "completed" and result.state.consecutive_failures == 1


def test_state_summary_is_serialisable(store):
    llm = ScriptedLLM(tool_turn(plan("Check"), ("analyze_match", {"vacancy_id": 1})), final_turn("ok"))
    result = run_agent("Check vacancy 1", llm, store, limits=AgentLimits(max_steps=3))
    summary = json.loads(json.dumps(result.state.summary()))
    assert summary["goal"] == "Check vacancy 1"
    assert summary["matches"]["1"]["score"] == 100
    assert summary["plan"] == [{"title": "Check", "status": "in_progress"}]


def test_control_tools_are_offered_with_data_tools(store):
    llm = ScriptedLLM(final_turn("hi"))
    run_agent("hello", llm, store)
    names = [t["name"] for t in llm.requests[0]["tools"]]
    assert names[:2] == ["update_plan", "ask_user"]
