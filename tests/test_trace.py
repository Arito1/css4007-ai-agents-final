"""Week 17: reading traces back (`python -m career_agent trace FILE`)."""

from __future__ import annotations

import pytest

from career_agent.agent import run_agent
from career_agent.cli import main
from career_agent.data import load_store
from career_agent.trace import TraceError, Tracer, format_trace, load_trace
from fakes import ScriptedLLM, final_turn, plan, tool_turn


@pytest.fixture(scope="module")
def store():
    return load_store()


def test_trace_of_an_approved_run_reads_as_steps(store, tmp_path):
    path = tmp_path / "run.jsonl"
    llm = ScriptedLLM(
        tool_turn(plan("Read the profile", "Check vacancy 1", "Apply"), ("get_profile", {})),
        tool_turn(("analyze_match", {"vacancy_id": 1}), ("draft_resume", {"vacancy_id": 1})),
        tool_turn(("save_application", {"vacancy_id": 1, "resume_id": "resume-1"})),
        tool_turn(("search_vacancies", {"query": "analyst", "city": "almaty"})),
        final_turn("Saved app-1."),
    )
    run_agent("Apply to vacancy 1", llm, store, approve=lambda request: True, tracer=Tracer(path))

    text = "\n".join(format_trace(load_trace(path)))
    assert text.startswith("goal: Apply to vacancy 1")
    assert "step 1: model -> update_plan, get_profile" in text
    assert "APPROVAL save_application:1 asked human: GRANTED" in text
    assert 'state.applications: [] -> ["app-1"]' in text
    assert 'validated as {"query": "analyst", "city": "Almaty"' in text  # alias resolved by validation
    assert "end: stop=completed outcome=partial" in text  # the plan was left open


def test_broken_traces_are_reported_not_crashed(tmp_path, capsys):
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"event": "run_start"}\nnot json\n', encoding="utf-8")
    with pytest.raises(TraceError, match="line 2"):
        load_trace(bad)
    (tmp_path / "empty.jsonl").write_text("", encoding="utf-8")
    with pytest.raises(TraceError, match="no events"):
        load_trace(tmp_path / "empty.jsonl")
    assert main(["trace", str(tmp_path / "missing.jsonl")]) == 2
    assert "Trace error: cannot read" in capsys.readouterr().err
