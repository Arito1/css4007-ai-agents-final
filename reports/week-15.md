# Semester Week 15 Progress Report

## Completed Work

No work was committed during semester Week 15 (7–13 December 2026). The repository history has no commits between the Week 14 commit `25f5638` (6 December) and 14 December.

The Week 15 topic (reliability and guardrails) was not skipped. It was done in Week 16 (14–20 December), together with the evaluation, and it is reported in [week-16.md](week-16.md) with the dates when the work was actually done. This report does not describe that work as Week 15 work.

## Important Commits

None in 7–13 December 2026. The last commit before this week is `25f5638` (Week 14, 6 December); the next is the Week 16 commit.

## Current Functionality

At the end of Week 15 the functionality was unchanged from Week 14:

- the agent loop with an explicit plan, replanning, `ask_user` and deterministic workflow rules;
- five working tools (three read tools and two draft tools) behind one execution path with argument validation and a permission check;
- explicit stop reasons;
- 106 offline tests.

`save_application` was in the permission table as a consequential tool, but it was not implemented, so it could not run.

## Problems Encountered

- I did not reserve time for the project this week, so the Week 15 plan from `week-14.md` was not started:
  - approval for `save_application`;
  - prompt-injection handling in code;
  - output verification;
  - the JSONL trace;
  - limits on retries and tokens.
- As a result, Weeks 15 and 16 had to be done in one week. That left less time for evaluation and for fixing what the evaluation finds before the final week.

## Solutions

- In Week 16 I did both weeks' work in the order the course requires: guardrails first, then the evaluation, then fixes based on its results. The evaluation was kept small and automated (12 scenarios × 3 runs on Haiku) so that it fit into one week.
- The work is reported with its real dates. Week 16 states that it includes the Week 15 plan.

## What I Learned

- The weekly plan only works if each week has some committed progress. A missed week does not disappear; it moves into the next one and squeezes the evaluation and improvement time, which is the part that cannot be done in a hurry.
- It is better to report a missed week honestly than to spread one week's commits over two reports. The commit history shows the real dates anyway.

## Next Week

Week 16 (14–20 December) covers both the Week 15 and the Week 16 plans:

- human approval for `save_application`, with a cap on approval requests;
- prompt-injection handling in code;
- verification of resume drafts and of the final answer;
- a JSONL execution trace and a token budget;
- the four mandatory guardrail tests;
- a scenario evaluation on `claude-haiku-5-5`, fixes, and the research paper presentation outline.
