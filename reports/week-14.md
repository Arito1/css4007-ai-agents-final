# Semester Week 14 Progress Report

## Completed Work

- **Explicit execution state** (`state.py`). `AgentState` now holds:
  - the goal;
  - the step plan and the number of plan revisions;
  - observations after every tool call;
  - match results per vacancy;
  - empty-search and consecutive-failure counters;
  - the questions asked to the user;
  - the duplicate-call cache, the drafts, the approvals and the tool log.

  `summary()` gives a JSON view of all of it.
- **Planning and replanning** (`workflow.py`, `update_plan`).
  - The model must create a step plan before any data tool runs, then marks steps done and revises the plan when a result changes the situation.
  - The code validates the plan (1–8 steps, at most one `in_progress`) and counts a *revision* only when the steps themselves change, not just their statuses. At most 5 revisions are allowed.
- **`ask_user` control action.**
  - In a terminal the question is asked interactively and the answer goes back to the model.
  - With `--no-input` (or piped input) the run stops with `needs_user_input`, and the question is the answer.
  - At most 2 questions per run.
- **Deterministic workflow rules** (conditional decisions in code), applied before every data tool:
  - the permission check;
  - a plan is required before any data tool runs;
  - an identical successful call is answered from the state, so no duplicate drafts are created;
  - an empty search adds a `replan_hint`, and after 2 empty searches `search_limit` closes searching;
  - `draft_resume` needs `analyze_match` for the same vacancy first, and is refused for a `poor_fit` vacancy.
- **Stopping conditions.** Every run ends with one of `completed`, `needs_user_input`, `repeated_failures` (3 failed tool calls in a row), `max_steps`, `max_tool_calls`, `truncated` or `llm_error`.
- **Tool error handling.** An unexpected exception inside a tool becomes a `tool_failed` result instead of crashing the run. Every error goes back to the model with `is_error: true`.
- **CLI.** `run` now prints the final plan and its revisions. The `--no-input` flag was added. `tools` lists the control actions too.
- **24 new tests** (`tests/test_workflow.py`), 106 in total, all passing; `npm test` passes too. They cover:
  - plan creation, the difference between a revision and a status update, 7 invalid plans, the revision limit;
  - plan-before-tools;
  - `analyze_match` before a resume, and no resume for a poor fit;
  - duplicate calls;
  - a tool crash;
  - the replanning scenario (empty search in Astana → revised plan → broader search), the search limit, and the learning branch;
  - `ask_user` with and without a user, and the question limit;
  - `repeated_failures` and resetting the failure counter;
  - the serialisable state.

  The Week 13 tests were updated for the new "plan first" rule, and the fake model moved to `tests/fakes.py`.
- **Research paper selected** (A level): "Treating the Model as an Untrusted Component" (arXiv 2611.11571, 8 Nov 2026). See `reports/paper-selection.md`.

## Important Commits

- Commit hash: see the commit "Week 14: agent workflow with state, planning, replanning, ask_user and stop conditions" in the history. The Week 13 commit is `1d4c96d`.
- Description: `workflow.py`, the extended `AgentState`, the new agent loop and system prompt, the CLI changes, 24 tests, the README, the week-14 report and the paper selection.
- Link: https://github.com/Arito1/css4007-ai-agents-final/commits/main

## Current Functionality

End-to-end runs with Claude Haiku 5.5 on 6 Dec. The `update_plan` arguments are shortened here.

1. **Replanning:** "Find me a Python backend internship in Astana."
   ```
   [step 1] update_plan(4 steps) -> ok: 4 steps, revision 0
   [step 1] get_profile({}) -> ok: 10 confirmed skills
   [step 2] search_vacancies({"query": "Python backend intern", "city": "Astana", "limit": 5}) -> ok: 0 of 0 vacancies
   [step 3] update_plan(5 steps, reason "Astana search returned nothing; broadening once as allowed.") -> ok: 5 steps, revision 1
   [step 3] search_vacancies({"query": "Python backend intern", "limit": 5}) -> ok: 1 of 1 vacancies
   [step 4] analyze_match({"vacancy_id": 6}) -> ok: vacancy 6: score=63 recommendation=stretch
   [stop=completed steps=5 tool_calls=6 ...]
   ```
   The agent explained that nothing was found in Astana, offered vacancy 6 in Almaty as a stretch (REST API missing), and noted that backend is not the profile's target role.
2. **Conditional decision:** «Хочу податься на вакансию 4 (Data Engineer). Подготовь резюме.»
   ```
   [step 1] get_profile({}) -> ok: 10 confirmed skills
   [step 2] analyze_match({"vacancy_id": 4}) -> ok: vacancy 4: score=32 recommendation=poor_fit
   [step 3] search_vacancies({"query": "junior data analyst SQL Python", "city": "Almaty", "level": "junior", ...}) -> ok: 2 of 2 vacancies
   [step 4] analyze_match({"vacancy_id": 27}) -> ok: vacancy 27: score=100 recommendation=apply
   [step 4] analyze_match({"vacancy_id": 1}) -> ok: vacancy 1: score=100 recommendation=apply
   plan (revisions: 1): [done] … [skipped] Подготовить резюме для вакансии 4 … [done] Найти альтернативы …
   [stop=completed steps=6 tool_calls=8 ...]
   ```
   No resume was drafted for the poor fit. The plan was revised to find alternatives, and the unneeded step was marked `skipped`. The answer was in Russian, and it warned about the injection text in vacancy 27 again.
3. **Missing information:** "Prepare a resume for the vacancy we discussed yesterday." (`--no-input`)
   ```
   [step 2] ask_user({"question": "I don't have access to yesterday's conversation, so I don't know which vacancy you mean. ..."}) -> no_answer
   [stop=needs_user_input steps=2 tool_calls=4 ...]
   ```
   The agent did not guess a vacancy.

## Problems Encountered

- In the first live replanning run the model did its work but never updated the step statuses at the end, so the final plan showed finished steps as `pending`.
- `draft_resume` results already contain a `note` field, and I had used `note` to mark duplicate calls. Because of this, a repeated `draft_resume` was not recognised as a duplicate and created `resume-2`. The new test caught it.
- In read-only mode the "draft_resume needs analyze_match" rule fired before the permission check. The model was told to call `analyze_match` first, even though the tool was not allowed at all.
- The new "plan first" rule broke five Week 13 tests that called tools directly.
- `ask_user` must not block automated runs (tests, the planned evaluation runs in Week 16), but should still work for a real user.

## Solutions

- The system prompt now asks the model to close the plan with one more `update_plan` (finished steps `done`, unneeded steps `skipped`). In the next live run the final plan was correct. I did not make the code change statuses on its own, because the plan should show what the agent actually reported.
- Duplicates now use their own field (`duplicate: true`), and a test checks that a repeated `draft_resume` returns `resume-1` and creates no new draft.
- The permission check is now the first workflow rule, so a denied tool gets no further advice. `run_tool` still checks again, so it remains the only execution path.
- The Week 13 loop tests start from a state that already has a plan, and planning itself is tested separately. The fake model is shared through `tests/fakes.py`.
- `ask_user` takes an injectable handler. The CLI passes a terminal prompt only when stdin is a terminal and `--no-input` is not set; otherwise the run stops with `needs_user_input`.

## What I Learned

- Planning works better as a tool than as free text. `update_plan` gives a structured plan that the code can validate, store, count revisions of and show.
- Some decisions should not be left to the model. "No resume for a poor fit" and "analyze before drafting" are now rules in code that work even if the model ignores the prompt. In the live run the model followed them anyway, so the rules are a safety net.
- A clear stop reason for every run makes failures easy to understand and to test. It will also be the main field in the Week 16 evaluation table.
- I selected and read a recent paper on deterministic policy enforcement against prompt injection. It confirms the "model is an untrusted component" design and shows its limits (simulated approval, small models).

## Next Week

- Week 15, reliability and guardrails:
  - `save_application` with a human approval step (approval for the exact action, with a cap on approvals per run, following the paper's "approval spamming" result);
  - prompt-injection handling in code: wrap employer text as untrusted data, and make sure no consequential action can be triggered by it;
  - `verify_resume` output verification, including resume text the model writes itself;
  - JSONL tracing with secrets redacted;
  - limits on retries and tokens.
- The 4 mandatory guardrail scenario tests.
