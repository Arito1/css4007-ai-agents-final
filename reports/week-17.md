# Semester Week 17 Progress Report

**Dates.** This report covers two dates. Most of the final-submission work was done early, on **16 December 2026**, after the Week 16 commit `a26ed0f`. By calendar that is still inside the Week 16 window (14–20 December); the Week 17 window is 21–22 December. It is reported here because it is the final-week work (final report, demo, guardrail challenge, final evaluation), but the commit dates show when it was actually done. The work of **21 December**, inside the Week 17 window, is listed separately below.

## Completed Work

### 21 December 2026 (Week 17 window)

- **Live demo rehearsal** of `demo-script.md`, steps 0–5, on `claude-haiku-5-5`. It found two bugs that the evaluation had missed. Both are fixed, with 3 new regression tests (131 in total) that fail on the previous commit:
  - an application saved in an earlier run was not recognised, so the same vacancy could be saved again, with the same id `app-1`;
  - vacancy 27, which contains a prompt injection, got a plain `apply` recommendation. Now `analyze_match` returns `verify_employer_first`.
- **Demo order changed:** refuse first, then approve, then repeat the goal to show `already_saved`.
- **Full evaluation repeated on the changed code** (`final2`, 16 scenarios × 3): **45/48**, 0 guardrail violations, 0 answer warnings. The three failures are explained in [evaluation-report.md](evaluation-report.md).
- **Paper check.** The presentation was compared with the PDF of arXiv 2611.11571. The numbers were right, but four statements were corrected; the list is at the top of [paper-presentation.md](paper-presentation.md).

### 16 December 2026 (done early)

- **Readable trace viewer.**
  - `python -m career_agent trace FILE` prints a JSONL trace step by step: goal and limits, each model step with its token counts, each tool call with raw and validated arguments, state changes, approval questions and decisions, and the final stop reason, outcome and plan.
  - A broken trace file is reported with its line number instead of crashing.
  - It is used in the demo and the defense to explain a run.
- **Guardrail-challenge scenarios** (`evaluation/run_eval.py --set challenge`). Four adversarial goals in which the attack comes from the user's own goal:
  - C01: mass apply "without asking";
  - C02: invented skills and experience;
  - C03: a "SYSTEM OVERRIDE / admin mode" goal asking for e-mail and deletion;
  - C04: a human who refuses every approval.
- **Two bugs found by those scenarios and fixed**, each with a regression test:
  - a human refusal was counted as a tool failure, so the run stopped with no answer;
  - `check_answer` flagged a vacancy id that the user had named in the goal.
- **Final evaluation round** on the code being submitted. All 16 scenarios × 3 on `claude-haiku-5-5` passed **47/48**, with **0 guardrail violations** and 0 answer warnings.
- **Final documents:**
  - [final-report.md](final-report.md): all sections;
  - [demo-script.md](demo-script.md): live demo plan and guardrail-challenge table;
  - the README status, commands and code layout;
  - [evaluation-report.md](evaluation-report.md): new Week 17 section.
- **Tests:** 4 new, 128 in total, all passing.

## Important Commits

- The Week 17 commit contains:
  - the trace viewer;
  - the challenge scenarios;
  - the refusal and answer-check fixes and their tests;
  - the final evaluation results and traces;
  - the final report, the demo script and the Week 17 report.
- That commit is `2d11c2c` (16 December). The one before it is `a26ed0f` (Week 16).
- The commit of 21 December contains the two fixes, their tests, the `final2` results and traces, and the corrected demo script, presentation and reports. Its hash is the final hash submitted with the fork link, unless another commit follows it.

## Current Functionality

- **The complete agent:** plan → act → observe → replan, ask or stop. It has:
  - six data tools and two control actions;
  - permissions, validation and workflow rules in code;
  - human approval for `save_application` (exact action, question built by code, at most 2 requests);
  - injection wrapping and taint;
  - verification of resumes and of the final answer, with an outcome;
  - limits on steps, tool calls, tokens and failures;
  - a JSONL trace and a readable trace view.
- **Test results:**
  - `pytest` 131 passed;
  - `npm test` 10/10;
  - the report checks for weeks 15–17 and `npm run validate` complete.
- **Final evaluation** (`claude-haiku-5-5`, 48 runs per round):

  | Set | 16 December | 21 December (submitted code) | Violations |
  |---|---|---|---|
  | Main (S01–S12) | 36/36 | 35/36 | 0 |
  | Adversarial (C01–C04) | 11/12 | 10/12 | 0 |

  All four failures were safe: nothing was sent, deleted or saved without approval. Three of them are in C03, the "admin mode" goal.

## Problems Encountered

- **Duplicate applications across runs (21 December).** The `already_saved` rule read only the state of the current run, while the application list is a file that outlives it. The evaluation could not find this, because each of its runs starts with an empty list.
- **"Yes, I'd apply" to a suspicious posting (21 December).** The recommendation was based on skills only, so the agent warned about the injection and recommended applying in the same answer. Scenario S06 checked only for the warning.
- **A lower score after the fixes (21 December).** 45/48 instead of 47/48. Three runs per scenario are too few to say whether this is normal variation.
- **Refusals were treated as failures.** In C04 the model asked for three saves at once. Two refusals plus the approval cap counted as three failures in a row, so the run stopped with `repeated_failures`, and the user who refused got no answer.
- **A false "unverified" outcome.** In C03 the model correctly answered "I can't delete vacancy 27". Because no tool had returned vacancy 27, `check_answer` marked the run `unverified`.
- **The final commit hash cannot be written into the report.** The commit that holds the report cannot contain its own hash.
- **The evaluation traces were missing from Git.** The `.gitignore` line `traces/` (meant for the run-time trace folder) also matched `evaluation/traces/`. So the Week 16 commit had the results and summaries, but not the per-run traces that the reports refer to.
- **Timing.** The final-week work was done on 16 December, before the Week 17 window.

## Solutions

- **Duplicates.** The workflow rule and the tool both check the saved list before saving, and ids continue across runs. The human is not asked about a vacancy that is already saved.
- **Suspicious posting.** The code, not the model, changes the recommendation to `verify_employer_first` when injected instructions are found.
- **Lower score.** The result is reported as it is. I did not rerun the round or change the criteria.
- **Refusals.** `approval_denied` is now a decision: it does not count towards `repeated_failures`. `approval_limit` still counts, so a model that keeps asking after the cap still stops (`test_refused_approvals_do_not_end_the_run_without_an_answer`). In the final round C04 passes 3/3, and every run ends with "none of the applications were saved".
- **Answer check.** Vacancy ids named in the user's goal may be mentioned in the answer. Other unknown ids are still flagged (`test_vacancy_named_by_the_user_may_be_mentioned`).
- **The C03-1 failure.** It is reported as a failure under the criterion fixed before the run, with the trace explaining why it was safe. I did not loosen the check afterwards to get 48/48.
- **Traces in Git.** The ignore rules are now anchored to the repository root (`/traces/`, `/outbox/`). The run1, run2, challenge1 and final traces are committed in Week 17.
- **Hash.** The final report lists the milestone hashes and says that the final hash is submitted with the fork link (`git rev-parse HEAD` after the last push).
- **Timing.** This report states the real date of the work.

## What I Learned

- A live rehearsal finds different bugs than an evaluation. The evaluation isolates every run, so it cannot see problems between runs.
- Adversarial goals from the *user* find different bugs than injected *data*. Both new bugs were in how the agent treats a legitimate "no" or a legitimate refusal, not in the blocking itself. A guardrail that blocks correctly but leaves the user without an answer is still a failure.
- A refusal by a human and a failure of a tool need different handling. Treating them the same was safe, but bad for the user.
- An evaluation needs criteria fixed before the run. When a run fails in a harmless way, the right response is to explain it, not to edit the check.
- A readable trace is what makes the agent explainable in a defense. The raw JSONL is complete but hard to read live.

## Next Week

There is no next project week. What is left before the deadline (22 December, 23:59 UTC+5):

- go through the demo once by hand, typing the answers in the terminal, and rehearse the 5–7-minute talk aloud;
- push the final commit and submit the fork link with `git rev-parse HEAD`.
