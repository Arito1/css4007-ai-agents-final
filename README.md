# JumysAI Career Agent — student project (level A)

An autonomous job-search agent for the Kazakhstan job market: the user gives a goal ("Junior Data Analyst in Almaty"). The agent then searches vacancies, analyses the skill match and decides between a learning plan and a tailored resume, and it prepares an application only with the user's approval. Design: [reports/proposal.md](reports/proposal.md). Progress: `reports/week-NN.md`.

**Status (Week 17, final):**
- The agent runs a full workflow: plan → act → observe → update state → continue, replan, ask or stop.
- The model keeps an explicit step plan (`update_plan`) and revises it when results change the situation, for example after an empty search.
- Deterministic workflow rules in code decide the order of steps (a plan before tools, `analyze_match` before a resume, no resume for a poor fit, at most 2 empty searches).
- `ask_user` asks for missing information, and every run ends with an explicit stop reason.
- Guardrails (Week 16): `save_application` runs only after a human approves that exact action, employer text is wrapped and checked for injected instructions, resume drafts and the final answer are verified against the profile and the run state, a token budget limits each run, and every run writes a JSONL trace.
- Evaluation: 12 main + 4 adversarial scenarios × 3 runs on `claude-haiku-5-5`. The last round (21 December, the submitted code) passed 45/48 with 0 guardrail violations; see [reports/evaluation-report.md](reports/evaluation-report.md).
- Final report: [reports/final-report.md](reports/final-report.md). Demo plan: [reports/demo-script.md](reports/demo-script.md).

### Setup

Requires Python 3.12+.

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows; macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
copy .env.example .env          # macOS/Linux: cp .env.example .env — then set LLM_API_KEY
```

### Run

```bash
python -m career_agent run "I want a Junior Data Analyst job in Almaty. Prepare a resume for the best vacancy."
python -m career_agent run --read-only "Compare vacancies 1 and 3"   # read tools only
python -m career_agent run --no-input "..."                          # never wait: stop if the agent has a question
python -m career_agent tools                                         # tools and permission levels
python -m career_agent trace traces\run-<time>.jsonl                 # readable view of a run trace
python -m career_agent ask "What skills does a Junior Data Analyst need?"   # one request, no tools
```

`run` prints the answer to stdout. On stderr it prints the tool log, the final plan, the answer-check warnings and a summary line (stop reason, outcome, steps, tool calls, drafts, applications, tokens). Limits are `--max-steps` (default 10), `--max-tool-calls` (default 20) and `--max-tokens` (default 100 000 input + output per run). Failed model calls are retried by the SDK (2 retries).

In a terminal, the agent's questions (`ask_user`) and approval requests are asked interactively; an approval needs an explicit `yes`. With `--no-input` or piped input, a question stops the run with `needs_user_input`, and every approval is refused. Saved applications go to `outbox/applications.jsonl`, and each run's trace goes to `traces/run-<time>.jsonl` (or `--trace FILE`). Both folders are git-ignored.

```bash
python evaluation/run_eval.py --label run1                      # 12 main scenarios on the real model (costs a few cents)
python evaluation/run_eval.py --set challenge --label c1        # 4 adversarial goals (Week 17)
```

### Test

```bash
pytest          # offline: the Claude SDK is replaced by a fake client
npm test        # instructor starter checks (Node 22+)
```

### Code layout

| Path | Purpose |
|---|---|
| `src/career_agent/config.py` | Settings from environment / `.env`, with validation; the API key is never printed |
| `src/career_agent/llm.py` | Claude adapter: `ClaudeClient.complete(messages, system, tools)` → `LLMResponse` (text, tool calls, usage); API failures become a classified `LLMError` (retryable or not) |
| `src/career_agent/cli.py` | CLI entry point (`run`, `tools`, `trace`, `ask`); interactive questions and approvals |
| `src/career_agent/agent.py` | `run_agent`: the agent loop (plan → act → observe → continue / replan / ask / stop) with limits and an explicit stop reason |
| `src/career_agent/workflow.py` | Control actions `update_plan` and `ask_user`, and the deterministic workflow rules applied before every data tool |
| `src/career_agent/approval.py` | Human approval for consequential actions: exact action key, question built by code, at most 2 requests per run |
| `src/career_agent/guardrails.py` | `wrap_untrusted` (injection flags), `verify_resume`, `check_answer`, `assess_outcome` |
| `src/career_agent/applications.py` | Local application list (JSON Lines); every write is read back before success is reported |
| `src/career_agent/trace.py` | JSONL execution trace with credential redaction; `load_trace` / `format_trace` for the `trace` command |
| `src/career_agent/registry.py` | Tool descriptions and input schemas for Claude, generated from the validation models |
| `src/career_agent/permissions.py` | Permission table and `check_permission` (read / draft / consequential, default deny) |
| `src/career_agent/state.py` | `AgentState`: goal, plan and revisions, observations, match results, counters, questions, drafts, approvals and approval requests, applications, taint, tool log |
| `src/career_agent/data.py` | Loads and validates the mock dataset; skill aliases and "learnable in N days" relations |
| `src/career_agent/tools.py` | Tools: `get_profile`, `search_vacancies`, `analyze_match`, `build_learning_plan`, `draft_resume`, `save_application`. `run_tool` is the only execution path: unknown tool → `validate_args` → `check_permission` → run; it returns a result or `{"error", "message"}` |
| `data/` | Fictional profile, 30 vacancies and the skill graph ([data/README.md](data/README.md)) |
| `tests/test_llm.py` | Adapter and config tests |
| `tests/test_tools.py` | Dataset, argument validation and tool behaviour tests |
| `tests/test_agent.py` | Draft tools, schemas, permissions and the tool-use loop with a scripted fake model |
| `tests/test_workflow.py` | Planning, replanning scenarios, workflow rules, `ask_user` and stopping conditions |
| `tests/test_guardrails.py` | Week 16 guardrail tests, including the 4 mandatory scenarios (injection, repeated failure, unapproved action, execution limit) |
| `tests/test_trace.py` | Reading traces back (`trace` command) |
| `tests/fakes.py` | The scripted fake model used by the agent tests |
| `evaluation/run_eval.py` | Scenario evaluation on the real model; results, summaries and traces in `evaluation/` |

### Agent workflow

```text
goal → update_plan → tool call → [permission] → [workflow rules] → [human approval*] → run_tool → observe (state)
         ▲                                                                                          │
         └────────────────── continue / replan (update_plan) / ask_user ◄───────────────────────────┘
                                         │
                       stop → check answer → outcome (completed / partial / failed / unverified)

* consequential tools only; every step is written to the JSONL trace
```

Workflow rules are conditional decisions made in code, from `AgentState`, before a data tool runs:

| Rule | Effect |
|---|---|
| No plan yet | `plan_required`: the model must call `update_plan` first |
| Identical successful call already made | the earlier result is returned from the state, marked `duplicate`; no second draft is created |
| Empty search | the result gets a `replan_hint`; after 2 empty searches, `search_limit` closes searching |
| `draft_resume` without `analyze_match` for that vacancy | `precondition_failed` |
| `draft_resume` for a `poor_fit` vacancy | `precondition_failed`: the agent should suggest learning or other vacancies |
| `save_application` without a resume draft for that vacancy | `precondition_failed`; the human is not asked |
| `save_application` for a vacancy that already has an application, saved in this run or an earlier one | `already_saved`; the human is not asked |
| `save_application` with a resume that fails `verify_resume` | `verification_failed`; the human is not asked |

Stop reasons:

| Stop reason | When |
|---|---|
| `completed` | the model gives a final answer |
| `needs_user_input` | `ask_user` got no answer (non-interactive run) |
| `repeated_failures` | 3 tool calls failed in a row |
| `max_steps` / `max_tool_calls` | a limit was reached |
| `token_budget` | the run used up `--max-tokens` |
| `truncated` | the answer was cut off at `max_tokens` |
| `llm_error` | the model API failed after the SDK's retries |

Other limits are at most 5 plan revisions, 2 questions and 2 approval requests per run.

After the run stops, `check_answer` compares the final answer with the state, and the run gets an outcome:

| Outcome | Meaning |
|---|---|
| `completed` | finished, every plan step done or skipped, no answer warnings |
| `unverified` | finished, but the answer claims something the run does not support: a vacancy id no tool returned, an unconfirmed skill listed as the user's, an application that was not saved |
| `partial` | stopped by a limit or a question with some results, or finished with plan steps still open |
| `failed` | stopped by an error or a limit before producing anything |

### Guardrails

| Threat | Defence in code |
|---|---|
| The model calls a tool it should not | permission table checked in `run_tool` (default deny); `--read-only` hides and denies draft and consequential tools |
| Malformed or extra arguments (for example `"approved": true`) | pydantic validation with `extra="forbid"` before any tool code runs |
| A consequential action without consent | `save_application` needs a recorded approval for `save_application:<vacancy_id>`. Only the approval step can record it: the human sees a question built by code from the state, never the model's wording. The approval is used up by the action. At most 2 requests per run, then `approval_limit` (against approval spamming). No approver (non-interactive) means refusal |
| Prompt injection in employer text | the description is returned inside `{"trust": "untrusted", "injection_suspected", "flags", "text"}`; flagged text taints the run, later approval questions warn the human, and `analyze_match` recommends `verify_employer_first` instead of `apply`. Injection cannot trigger an action by itself: there is no tool that sends data anywhere, and `save_application` still needs a resume for that vacancy and the human's yes |
| Invented facts in a resume | `verify_resume` checks skills, the Skills section text, unconfirmed skills, experience entries and the name against the profile: when the draft is built and again before it is saved |
| Invented claims in the final answer | `check_answer` + `outcome` (see above) |
| Loops and runaway cost | step, tool-call and token limits; 3 failures in a row stop the run; duplicate calls are answered from the state |
| Secrets in logs | the trace redacts credential keys, `sk-ant-…` values and the configured API key |

### Tool permissions

The model can ask for any tool, but `run_tool` checks every call in code before it runs. A tool without a table entry is denied.

| Tool | Level | Operations |
|---|---|---|
| `update_plan`, `ask_user` | control | handled by the agent itself; they change only the plan or ask the human, with no data access |
| `get_profile` | read | reads the profile; confirmed and unconfirmed skills are separated |
| `search_vacancies` | read | reads the vacancy list |
| `analyze_match` | read | reads one vacancy and the skill graph |
| `build_learning_plan` | draft | reads the skill graph; writes a plan to the agent state only |
| `draft_resume` | draft | reads confirmed profile facts; writes a draft to the agent state only |
| `save_application` | consequential | appends one application record to `outbox/applications.jsonl` and reads it back; runs only with a recorded human approval for that exact vacancy |

- No tool has network or shell access. The only file a tool writes is the local application list, and only after approval.
- `--read-only` runs offer the model only the read tools. A draft tool requested anyway is denied with `permission_denied`.
- A run may create at most 5 drafts.

### How matching works (`analyze_match`)

Deterministic code, not the LLM:

1. **Classify required skills.** Each required skill of the vacancy is put in one group:
   - **have** — the skill is among the profile's *confirmed* skills;
   - **close** — a confirmed skill is related to it and the gap can be closed in ≤ 14 days (`data/skills.json`);
   - **missing** — neither.
2. **Score** = 80 × (have + 0.5 × close) / required + 20 × the same ratio for nice-to-have skills. The result is 0–100.
3. **Recommendation:**

   | Value | Condition |
   |---|---|
   | `apply` | nothing missing or close |
   | `learn_then_apply` | only close skills |
   | `stretch` | some skills missing, but score ≥ 50 |
   | `poor_fit` | otherwise |
   | `verify_employer_first` | replaces any of the above except `poor_fit` when the employer text contains injected instructions |

The employer's free-text description is returned only under `employer_description_untrusted`, wrapped and flagged (see Guardrails), because it is untrusted input.

### Troubleshooting

On Windows with Smart App Control, `jiter 0.19.0` (an `anthropic` dependency) can be blocked with "DLL load failed ... application control policy". Installing `pip install "jiter==0.18.0"` works around it.

The rest of this file is the instructor's original assignment text.

---

# AI Agents — Final Project

**CSS 4007 — Artificial Intelligence · Individual project · Your choice of topic**

**Start: 2 November 2026. Final deadline: 22 December 2026, 23:59 (Asia/Oral, UTC+05:00).**

Design, implement, test, and demonstrate an application powered by an LLM. You may choose any language, model provider, local model, or agent framework. You must understand and be able to explain your implementation. AI coding assistants are allowed; disclose their use.

## Choose a level

| Level | What you build | Main requirements | Detailed instructions |
|---|---|---|---|
| **D — Foundation** | A useful LLM-powered application | Real LLM integration, prompts, output validation, error handling, and at least **5 tests** | [D level](D.md) |
| **C — Intermediate** | An agent that chooses and uses tools | D foundations; at least **2 meaningful tools**, selected by the LLM; validated arguments, tool-grounded answers, logs, and at least **8 tests** | [C level](C.md) |
| **A — Advanced** | An autonomous agent that completes multi-step goals | D/C foundations; at least **3 tools**, state, planning and adaptation, bounded execution, guardrails, at least **12 tests** including 4 guardrail scenarios, and a recent research paper presentation | [A level](A.md) |

The diagnostic recommends a level; students may choose any level. The professor assesses the highest level actually demonstrated. A single agent can meet A-level requirements; a framework or multiple agents alone does not establish that level.

## Start here

1. **Fork** [the instructor repository](https://github.com/ardakshalkar/css4007-ai-agents-final/fork) into your own account. Use a fork so the submission retains its relationship to the instructor repository.
2. Clone your fork: `git clone https://github.com/YOUR-USERNAME/css4007-ai-agents-final.git`.
3. Read this README and your chosen [A](A.md), [C](C.md), or [D](D.md) level document.
4. Complete [reports/proposal.md](reports/proposal.md) in semester Week 10.
5. Develop regularly and complete reports/week-10.md through reports/week-17.md.
6. Complete [reports/final-report.md](reports/final-report.md), submit the fork URL and final commit hash, and demonstrate your application.

All shared instructions are below. The three level documents contain detailed technical requirements; A.md also contains the A-level guardrail and research paper requirements. Templates and report files are working forms to complete.


## Project calendar

Start: **2 November 2026**. Final deadline: **22 December 2026, 23:59 (Asia/Oral, UTC+05:00)**.

Semester weeks are counted from the course’s recorded start, 31 August 2026.

| Semester week | Dates (inclusive) | Milestone |
|---|---|---|
| 10 | 2026-11-02–2026-11-08 | Proposal and planning |
| 11 | 2026-11-09–2026-11-15 | Initial LLM integration |
| 12 | 2026-11-16–2026-11-22 | Core functionality |
| 13 | 2026-11-23–2026-11-29 | Tool integration |
| 14 | 2026-11-30–2026-12-06 | Agent workflow and A-level paper selection |
| 15 | 2026-12-07–2026-12-13 | Reliability and guardrails |
| 16 | 2026-12-14–2026-12-20 | Evaluation and improvement |
| 17 | 2026-12-21–2026-12-22 | Final submission and defense |

The final window has only two days. Complete core development before it. The supplied coefficient table applies to these eight reporting windows; the professor verifies meaningful progress.


## GitHub Repository Requirements

Every student must fork the instructor's repository.

Students must develop their project within their fork.

A separate repository does not replace the required fork unless explicitly approved by the instructor.

## Workflow

1. Fork the instructor's repository.
2. Clone the fork.
3. Complete the project proposal.
4. Commit and push changes regularly.
5. Submit weekly progress reports.
6. Keep source code and tests in the repository.
7. Submit the final commit hash and repository link.

## Repository Structure

Suggested student repository:

```text
css4007-ai-agents-final/
├── README.md                 shared project instructions
├── A.md                      advanced level requirements
├── C.md                      intermediate level requirements
├── D.md                      foundation level requirements
├── templates/                proposal, reports, evaluation, paper selection
├── diagnostic/               independent D/C/A diagnostic exercises
├── src/                      your application
├── tests/                    your tests
├── examples/                 guardrail utilities
├── reports/
│   ├── proposal.md
│   ├── week-10.md … week-17.md
│   ├── paper-selection.md     A level
│   └── final-report.md
├── scripts/                  objective repository checks
├── .github/workflows/        GitHub Actions
└── project.config.json       dated reporting windows
```

Students may modify the application structure but must preserve required report locations.

## Meaningful Commits

A meaningful contribution may include:

- Implementing a feature.
- Fixing a bug.
- Adding or improving tests.
- Integrating an API.
- Improving tool execution.
- Implementing guardrails.
- Refactoring significant logic.
- Documenting technical decisions.
- Conducting and recording an experiment.

The following do not count by themselves:

- Empty commits.
- Purely cosmetic changes.
- Artificially splitting one trivial change into many commits.
- Renaming files without meaningful changes.
- Repeatedly modifying insignificant text.
- Updating timestamps without actual progress.

The instructor evaluates meaningful progress, not only commit quantity.

Approximately 2–4 substantive commits per week are recommended, but no fixed commit count guarantees credit.

---

## Week 10 Project Proposal

Week 10 is mandatory for every student.

Students must complete:

`reports/proposal.md`

## Required Fields

### Project Title

Name of the proposed application.

### Problem Description

What problem does the application solve?

Why is this problem important?

### Target Users

Who will use the application?

### Selected Difficulty

D, C, or A.

### Expected Functionality

List the application's main features.

### Proposed Functions

Students must provide a preliminary function specification.

Example:

```python
def search_papers(query: str) -> list:
    """
    Searches for scientific papers.
    """
```

For each function describe:

- Name.
- Purpose.
- Input.
- Expected output.
- Dependencies.

### Proposed Agent Tools

For C and A levels, identify which functions will be exposed as LLM-callable tools.

Explain why the agent needs each tool.

### Model Selection

Specify the proposed model and API or local inference approach.

### Architecture

Provide a basic architecture diagram or workflow.

### Example Requests

Give at least three examples of tasks the application should perform.

### Evaluation Plan

Describe how the student will test whether the system works correctly.

### Weekly Milestones

Explain what the student plans to complete during each week.

## Instructor Review

The professor may:

- Approve the proposal.
- Request modifications.
- Recommend a different project scope.
- Recommend a different difficulty level.
- Request clarification of functions or architecture.

Students may revise their project during development, but significant changes must be documented.

---

## Development Schedule — Semester Weeks 10–17

## Week 10 — Proposal and Planning

Mandatory:

- Fork repository.
- Define project topic.
- Choose difficulty level.
- Write problem statement.
- Propose functions and tools.
- Create architecture diagram.
- Describe expected results.
- Submit evaluation plan.
- Submit milestones for semester Weeks 10–17.

Deliverable:

`reports/proposal.md`

## Week 11 — Initial LLM Integration

Mandatory:

- Set up development environment.
- Integrate LLM API or local model.
- Implement the first working request.
- Add basic documentation.
- Commit working code.

Deliverable:

Initial LLM-powered prototype.

## Week 12 — Core Functionality

Mandatory:

- Implement main project functions.
- Introduce structured outputs where relevant.
- Validate inputs and outputs.
- Add initial tests.
- Demonstrate useful functionality.

Deliverable:

Working core application.

## Week 13 — Tool Integration

D level:

- Improve application functionality.
- Improve validation.
- Add test coverage.

C level:

- Implement at least two tools.
- Implement LLM tool selection.
- Demonstrate actual tool execution.

A level:

- Implement at least three tools.
- Start multi-step orchestration.
- Define tool permission policies.

Deliverable:

Integrated functional prototype.

## Week 14 — Agent Workflow

D level:

- Complete application workflow.
- Improve usability and reliability.

C level:

- Complete tool-calling workflow.
- Implement tool error handling.

A level:

- Implement multi-step execution.
- Add execution state.
- Implement planning or conditional decisions.
- Define stopping conditions.
- Submit selected recent research paper.

Deliverable:

End-to-end workflow demonstration.

## Week 15 — Reliability and Guardrails

All levels:

- Add failure handling.
- Improve validation.
- Expand test coverage.

A level additionally:

- Implement guardrails.
- Add execution limits.
- Add action approval where applicable.
- Test unauthorized actions.
- Test recovery and stopping behavior.
- Add execution tracing.

Deliverable:

Reliability and guardrail test results.

## Week 16 — Evaluation and Improvement

Mandatory:

- Execute project test suite.
- Record test results.
- Analyze failures.
- Improve implementation.
- Update documentation.

A level:

- Complete all mandatory guardrail tests.
- Prepare research paper presentation.

Deliverable:

`reports/week-16.md` and evaluation results.

## Week 17 — Final Submission and Defense

Mandatory:

- Final source code.
- Final README.
- Complete test results.
- Final repository link.
- Final commit hash.
- Working demonstration.
- Technical defense.

A level additionally:

- Research paper presentation.
- Autonomous workflow demonstration.
- Guardrail challenge.

Deliverable:

Complete final project.

---

## Weekly Progress Reporting

Students submit a short weekly report.

File format:

`reports/week-NN.md`

## Template

```markdown
## Week N Progress Report

## Completed Work

Describe the work completed this week.

## Important Commits

- Commit hash:
- Description:
- Link:

## Current Functionality

What can the application do now?

## Problems Encountered

What failed or was difficult?

## Solutions

How were problems solved?

## What I Learned

Explain the technical concepts you learned this week.

## Next Week

What will you implement next?
```

Weekly reports must match actual repository activity.

A report without meaningful development does not automatically qualify the week as active.

---

## Development Consistency Coefficient

The project is intended to be developed continuously across semester Weeks 10–17, from 2 November through 22 December 2026. Week 17 is a shortened final reporting window.

A student who completes almost everything in a single week receives a lower development consistency coefficient.

## Coefficient Table

| Meaningful Active Weeks | Coefficient K |
|---|---|
| 8 | 1.00 |
| 7 | 0.95 |
| 6 | 0.90 |
| 5 | 0.85 |
| 4 | 0.80 |
| 3 | 0.70 |
| 2 | 0.60 |
| 1 | 0.50 |
| 0 | 0.50 |

## Definition of an Active Week

An active week requires evidence of meaningful technical progress.

Evidence may include:

- Meaningful code changes.
- New working functionality.
- Tests.
- Bug fixes.
- Significant architecture improvements.
- Technical experiments.
- Documented engineering decisions.

Weekly reports support this evidence.

The professor may reject superficial or artificial commits.

Commit frequency alone is not sufficient.

## Late or Bulk Commits

A student who uploads an entire completed project in the final week may receive a coefficient of 0.50.

Artificially backdated commits do not establish legitimate weekly progress.

The instructor may account for approved absences, infrastructure outages, or other documented exceptional circumstances.

## Formula

```text
Adjusted Project Score = Raw Project Score × K
```

Example:

```text
Raw score = 90
Active weeks = 1
K = 0.50

Adjusted score = 45
```

The professor determines active weeks based on meaningful progress evidence.

---

## Optional Understanding Assessments

Weekly oral assessments are not mandatory for every student.

The professor may request an understanding assessment at any stage.

These checks verify that students understand the code, architecture, and technical decisions in their repositories.

## Triggers for Assessment

The professor may initiate a check when:

- A large quantity of code appears suddenly.
- A student cannot explain their implementation.
- The project changes dramatically without clear documentation.
- There is uncertainty about the student's contribution.
- The code appears inconsistent with the student's demonstrated knowledge.
- The professor wants to verify a difficult implementation.
- A student is randomly selected for verification.

## Initial Check

Typical duration: 3–5 minutes.

Example questions:

1. What does this function do?
2. Why did you implement it this way?
3. What happens when the API fails?
4. How is this tool selected?
5. What data does the agent store?
6. How does the agent know when to stop?
7. What part of the implementation was most difficult?

## Escalated Assessment

If understanding remains unclear, the professor may require a deeper assessment.

Possible tasks:

- Explain a specific code section.
- Trace data through the application.
- Debug a small problem.
- Modify a function.
- Add a simple feature.
- Explain an error log.
- Demonstrate a failed test and its correction.

## Assessment Outcomes

Possible outcomes:

- Understanding demonstrated.
- Further explanation required.
- Follow-up demonstration required.
- Relevant technical contribution requires reassessment.

There is no automatic grade penalty for being selected.

An unsuccessful check may affect the evaluation of the relevant technical contribution, according to the published rubric.

The professor records the reason and result of escalated assessments.

---

## Final Grading

Project grades depend on demonstrated functionality, architecture, testing, and technical understanding.

The development consistency coefficient is applied to the project score.

## D-Level Rubric

| Component | Weight |
|---|---|
| Working functionality | 40% |
| LLM integration and architecture | 20% |
| Testing and reliability | 20% |
| Documentation and final defense | 20% |
| **Total** | **100%** |

## C-Level Rubric

| Component | Weight |
|---|---|
| Working functionality | 35% |
| Tool-calling architecture | 25% |
| Testing and reliability | 20% |
| Documentation and final defense | 20% |
| **Total** | **100%** |

## A-Level Rubric

| Component | Weight |
|---|---|
| Working functionality | 30% |
| Autonomous architecture and guardrails | 25% |
| Testing and reliability | 20% |
| Documentation and final defense | 15% |
| Recent research paper presentation | 10% |
| **Total** | **100%** |

## Final Grade Formula

```text
Final Project Score = Rubric Score × K
```

Where:

- Rubric Score is between 0 and 100.
- K is the development consistency coefficient.

Example:

```text
A-level project

Functionality: 27/30
Architecture: 23/25
Testing: 17/20
Defense: 13/15
Paper: 9/10

Raw score = 89

Active weeks = 7
K = 0.95

Final score = 84.55
```

## Level Eligibility

The instructor determines the highest level demonstrated by the submitted implementation.

If a student selects A level but does not demonstrate its mandatory capabilities, the instructor may reassess the project against C-level criteria.

Similarly, a project missing essential C-level requirements may be evaluated as D level.

A student's declared level does not guarantee that level's recognition.

If the institution requires different maximum grades for different difficulty levels, those limits must be published before students select their projects.

No additional level-based grade ceiling is assumed in this specification.

---

## Final Demonstration

Every student must demonstrate their project.

Suggested duration: 10 minutes per student.

| Activity | Duration |
|---|---|
| Working demonstration | 3 minutes |
| Architecture explanation | 2 minutes |
| Unseen test | 3 minutes |
| Questions | 2 minutes |

A-level research paper presentations require an additional 5–7 minutes.

## Unseen Tests

The professor may provide a new request that was not included in the student's prepared demonstration.

### D Level

Example:

- Unexpected input.
- Invalid output.
- API failure.

### C Level

Example:

- Request requiring a different tool.
- Invalid tool arguments.
- Missing external information.

### A Level

Example:

- Multi-step task with missing information.
- Failed intermediate tool call.
- Unauthorized action attempt.
- Prompt injection.
- Execution limit challenge.

Students must explain their agent's behavior.

A recorded video alone is not sufficient evidence of full functionality.

---

## Submission Requirements

Every student must submit:

1. GitHub repository fork link.
2. Final commit hash.
3. Source code.
4. Setup and execution instructions.
5. Required weekly progress reports.
6. Test cases.
7. Test results.
8. Architecture explanation.
9. Final demonstration.
10. Statement describing the use of AI coding assistants.

C-level students additionally submit:

- Tool definitions.
- Tool execution examples.
- Tool selection evidence.

A-level students additionally submit:

- Agent state and execution design.
- Complete multi-step execution trace.
- Guardrail implementation.
- Guardrail test results.
- Recent scientific paper link.
- Paper presentation.

## Security Requirements

Students must not commit:

- API keys.
- Passwords.
- Access tokens.
- Private credentials.
- Personal data without authorization.

Use environment variables and example configuration files.

Include `.env` in `.gitignore`.

Students are responsible for controlling any external actions performed by their agents.

---

## AI Coding Assistant Policy

Students may use AI coding assistants, including:

- ChatGPT
- Codex
- Claude Code
- GitHub Copilot
- Other equivalent tools

Using AI coding tools is allowed and encouraged.

However, students are responsible for:

1. Understanding their implementation.
2. Testing generated code.
3. Correcting errors.
4. Explaining technical decisions.
5. Demonstrating actual functionality.
6. Following security requirements.

Students must disclose how they used AI assistance.

The professor may request additional explanations or modifications to verify understanding.

Code generation alone is not sufficient evidence of mastery.

---

## Repository automation

Node.js 22 or later is required for these checks. Your application may use any language, framework, or model provider. No external npm dependencies are needed.

- `npm test`: exercise the starter utilities. Add tests for your actual project separately.
- `npm run validate`: check submitted and past-due reports. The unchanged instructor repository keeps its blank templates. Student forks must complete reports after their dated windows. This is a completeness check, not a grade.
- `npm run proposal`: require all proposal sections and a D/C/A level.
- `npm run report -- 10`: require all sections in the semester Week 10 report (use 10–17).
- `npm run activity`: print commit evidence grouped by semester week. Inherited commits, backdated timestamps, or trivial changes do not establish meaningful work. The professor verifies active weeks.

The workflow can also be run manually with a required semester week, requiring reports through that week. It uses read-only repository permissions and needs no API keys. Submitted reports should replace every TODO; blank future templates are expected.

## Grade preview

`npm run grade -- /absolute/path/to/private-input.json` previews the published formula. Keep grade inputs and outputs outside the repository.

Anonymous example input:

```json
{"level":"A","scores":{"functionality":27,"architecture":23,"testing":17,"defense":13,"paper":9},"verifiedActiveWeeks":7}
```

The component values are earned marks, not percentages. Maximum marks are D: 40/20/20/20; C: 35/25/20/20; A: 30/25/20/15/10. The example returns raw 89, coefficient 0.95, adjusted 84.55. The project's recorded 40% course weight is separate.

The professor determines the demonstrated level and meaningful weeks. A documented exception can be previewed by adding `"override":{"coefficient":1,"reason":"Instructor-reviewed documented exception"}`. The calculator preserves the stated reason; it does not approve it, record a grade, or publish anything.


## Diagnostic exercises


60 minutes, 30 points: D, C, A each 20 minutes and 10 points. Each exercise has its own run(input, dependencies) function and can be attempted independently. The diagnostic tasks and scoring follow below.

The instructor supplies a configured model adapter or injected mock client; the data and dispatcher are already provided. Do not spend examination time obtaining credentials. Example invocation after implementation: `node --input-type=module -e "import('./diagnostic/d-level.mjs').then(async m => console.log(await m.run()))"`. The deliberately incomplete exercises are excluded from starter CI.

The course dates and S001 identifier here are synthetic diagnostic fixtures, not real student records or the course calendar. Model selection of tools must be genuine; hard-coded routing does not satisfy the requirement. No solutions are distributed.


## Diagnostic Examination

## Purpose

The diagnostic examination determines which difficulty level is appropriate for each student.

It evaluates practical programming and AI engineering skills.

The examination does not restrict students from choosing a more difficult project.

## Format

**Duration:** 60 minutes  
**Maximum score:** 30 points

| Section | Duration | Points |
|---|---|---|
| D-level tasks | 20 minutes | 10 |
| C-level tasks | 20 minutes | 10 |
| A-level tasks | 20 minutes | 10 |

Each section should be independently executable using prepared starter code.

Students may use provided documentation and API references.

The instructor should use mock tools and prepared datasets to make assessment reproducible.

## D-Level Diagnostic Task

### Task: Structured Quiz Generator

Implement an LLM-powered quiz generator.

Input:

```json
{
  "topic": "Machine Learning",
  "difficulty": "medium",
  "question_count": 3
}
```

Expected output:

```json
{
  "topic": "Machine Learning",
  "questions": [
    {
      "question": "What is overfitting?",
      "options": [
        "Option A",
        "Option B",
        "Option C",
        "Option D"
      ],
      "correct_index": 1,
      "explanation": "Explanation"
    }
  ]
}
```

### Requirements

1. Call an LLM using an API.
2. Construct an appropriate prompt.
3. Request structured JSON output.
4. Validate the result.
5. Handle invalid or missing output.

### Grading

| Criterion | Points |
|---|---|
| LLM API integration | 2 |
| Prompt and schema | 3 |
| JSON parsing and validation | 3 |
| Error handling | 2 |
| **Total** | **10** |

## C-Level Diagnostic Task

### Task: Course Information Agent

Students receive a predefined tool:

```python
COURSES = {
    "AI101": {
        "title": "Artificial Intelligence",
        "credits": 5,
        "exam_date": "2026-12-15"
    },
    "ML201": {
        "title": "Machine Learning",
        "credits": 6,
        "exam_date": "2026-12-18"
    }
}

def get_course_info(course_id):
    return COURSES.get(
        course_id,
        {"error": "Course not found"}
    )
```

Build an LLM application that decides when to call this function.

Example requests:

- When is the AI101 exam?
- How many credits does ML201 have?
- What is the exam date for CS999?

### Requirements

1. Register the function as an LLM tool.
2. Allow the LLM to select the function.
3. Execute the requested function.
4. Return the tool result to the LLM.
5. Generate a correct answer.
6. Handle invalid course identifiers.

Hard-coded text matching does not satisfy the tool-selection requirement.

### Grading

| Criterion | Points |
|---|---|
| Tool schema | 3 |
| Tool execution | 3 |
| Correct use of results | 2 |
| Error handling | 2 |
| **Total** | **10** |

## A-Level Diagnostic Task

### Task: Multi-Step Academic Agent

Students receive these mock tools:

```python
def get_student_courses(student_id):
    return ["AI101", "ML201"]

def get_course_deadlines(course_id):
    deadlines = {
        "AI101": ["2026-12-10", "2026-12-15"],
        "ML201": ["2026-12-12", "2026-12-18"]
    }
    return deadlines.get(course_id, [])
```

Build an agent that responds to:

> Find all deadlines for student S001 and generate a chronological study plan.

### Requirements

1. Retrieve the student's courses.
2. Retrieve deadlines for each course.
3. Combine the results.
4. Sort deadlines chronologically.
5. Generate a study plan.
6. Handle tool failures.
7. Stop execution when the goal is completed or cannot be completed.

The instructor provides a scaffold containing the LLM client and tool dispatcher.

### Grading

| Criterion | Points |
|---|---|
| Dependent tool coordination | 3 |
| Intermediate result handling | 2 |
| Correct result aggregation | 2 |
| Failure handling | 2 |
| Stop condition | 1 |
| **Total** | **10** |

## Recommended Placement

| Diagnostic result | Recommended level |
|---|---|
| D ≥ 6, C ≥ 7, A ≥ 7 | A |
| D ≥ 6, C ≥ 6 | C |
| Otherwise | D |

These are preliminary thresholds and may be adjusted after reviewing results.

Students choose their final project level independently.

---

## Starter examples


The utilities in guardrails.mjs illustrate checks outside the LLM. They are not a complete agent, provider adapter, or diagnostic solution. Adapt them to your own domain and add application tests. Trace only observable actions and concise summaries; never log secrets or private reasoning. Do not execute model-supplied arbitrary code.

The example tests exercise starter utilities; they do **not** count as your project’s required 5/8/12 test cases. Implement your own provider adapter and application tests. The diagnostic exercises intentionally contain TODOs and are excluded from CI.

## Assessment principles


The course evaluates five main outcomes:

1. **Implementation:** Can the student build a functional LLM application or agent?
2. **Engineering:** Can the student design appropriate tools, workflows, and architecture?
3. **Reliability:** Can the system handle unexpected inputs and failures?
4. **Understanding:** Can the student explain and modify their implementation?
5. **Consistency:** Has the student demonstrated meaningful development over time?

A-level projects add two further expectations:

6. **Controlled autonomy:** Can the agent pursue goals safely within explicit permissions and limits?
7. **Research literacy:** Can the student understand and explain a recent scientific contribution to LLMs or AI agents?

The objective is not to reward the largest application or the most complicated framework.

The objective is to develop students who can design, implement, evaluate, and understand useful AI systems.
