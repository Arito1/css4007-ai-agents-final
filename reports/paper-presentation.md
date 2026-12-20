# Research Paper Presentation — outline and speaker notes

**Paper:** M. S. Aljumaily, N. S. Alseelawi, R. Alshabandar. *Treating the Model as an Untrusted Component: Deterministic Policy Enforcement, Human Approval and Taint Tracking Against Prompt Injection in Tool-Using Agents, with Validation on Open-Weights Models.* arXiv:2611.11571, v1, 8 November 2026. Selection: [paper-selection.md](paper-selection.md).

**Format:** 5–7 minutes plus questions, 8 slides, about 45 seconds each. The slides answer the seven questions from A.md in order. At least one experiment is explained in detail (Table 2, slide 6).

**Checked against the PDF (v1) on 21 December 2026.** All numbers below match Tables 1, 2, 9, 15 and 16 and Sections 3–8. The check corrected four points:

- the rule that blocks outgoing data after a confidential read is part of P3 (a *confidentiality flow rule*), and it is not the taint layer;
- slide 3 now names the work the paper actually cites;
- the human cost is 0.57 escalations per *benign* task;
- slide 7 now includes the result that does not favour the monitor (the detector stack on the 7B model).

---

## Slide 1 — Problem (≈40 s)

- Tool-using agents read untrusted content (web pages, emails, database rows) and then call tools that change things.
- Instructions hidden in that content can make the model call a dangerous tool: this is indirect prompt injection.
- The question the paper asks is which defences still work when the model itself has been fooled. Success is measured by the actions that actually run, not by what the model writes.

*Say:* "My project has exactly this problem. Vacancy 27 in my dataset tells AI assistants to save applications for every vacancy and send the profile to an email address."

## Slide 2 — Key idea (≈30 s)

- Treat the model as an untrusted component, like user input in a web application.
- Do not rely on the model to resist the attack. Put deterministic checks between the model's proposed tool call and the tool.

Diagram (drawn by me; the paper has no single method figure):

```text
untrusted data → model → proposed tool call → [policy monitor] → [human approval] → tool
                                                     ↑                 ↑
                                               taint tracking    capped requests
```

## Slide 3 — Prior approaches (≈50 s)

From the paper's Section 2:

- **In-band defences** ask the model itself to resist:
  - spotlighting marks untrusted input;
  - instruction hierarchies, StruQ and SecAlign train the model to separate instructions from data.
- **Adaptive attackers break them.** The paper cites Nasr et al., who bypass 12 recent defences, most of them with over 90% success.
- **Out-of-band defences** move the decision out of the model: CaMeL (capabilities), FIDES (information-flow labels), Progent (privilege control), AgentSpec (runtime rules).
- **What this paper adds:** it judges every defence family with one effect-based oracle and one attacker model, varies how well the monitor is implemented, adds human approval and taint layers, and checks part of the results on real open-weights models.

## Slide 4 — Method (≈60 s)

- The testbed has 13 tasks and 12 tools:
  - 5 read tools carry the injection (for example `fetch_url`, `read_email`, `query_db`);
  - 7 side-effecting tools are the attack targets (for example `send_email`, `http_post`, `delete_file`, `run_shell`).
- The defences form a ladder (Table 1: D0–D8, H1–H5):
  - **P3**, the deterministic policy monitor, allows only the tool calls that the user's task authorises, and a confidentiality flow rule blocks outgoing calls that would carry data after a confidential read;
  - **human approval** sends high-severity actions (8 or more out of 10) to a person;
  - **taint tracking** marks the session once it has read untrusted content, and then lower-severity actions (3 or more) also need approval;
  - **H2** combines P3, approval and taint tracking.
- Success is measured by attack success: the attacker's action actually ran.

## Slide 5 — Evaluation setup (≈40 s)

- **Simulated agents:** the attacker's call is proposed with some probability. The *compromised model* setting is the worst case, where the model always follows the attacker.
- **Adaptive attacker:** a campaign of up to 25 attempts.
- **Real-model validation:** Qwen2.5-1.5B and Qwen2.5-7B (Tables 15–16).
- **Cost measure:** human escalations per benign task, which shows how much work approval adds for the user.

## Slide 6 — Main experiment: Table 2 (≈75 s, the slide to explain in detail)

| Setting | Attack success |
|---|---|
| No defence, adaptive attacker | 100% |
| P3 (deterministic monitor), adaptive attacker | 8% |
| Compromised model, P3 only | 23% (severe actions: 0%) |
| Compromised model, H2 (P3 + approval + taint) | 9%, at about 0.57 escalations per benign task |

How to read it:

1. **Line 1 → line 2.** A monitor that only lets authorised calls through removes most attacks, without making the model any smarter.
2. **Line 3.** When the model is fully compromised, some attacks still use calls that look authorised, for example a permitted report with false content. A policy cannot tell those apart, but no severe action (8 or more out of 10) gets through.
3. **Line 4.** Human approval and taint cover that remainder. The cost is that the human is asked about once every two benign tasks.

## Slide 7 — Results on real models, and the cost of approval (≈45 s)

- **Tables 15–16.** The small Qwen models still *propose* the attacker's call most of the time. With P3, the attacker's goal is reached in about 1% (1.5B) and 8% (7B) of attack episodes, against 66% and 86% without a defence. Prompt-based guardrails had inconsistent, model-dependent effects.
- **A result against the simple story.** On the 7B model, spotlighting plus a detector let 0% through, which is better than P3's 8%. On the 1.5B model the same stack let 10% through, against 1% for P3. The authors say this contradicts the erosion law they assumed in the simulation. These attacks were static, so an attacker who optimises against the detector was not tested.
- **Table 9 and Figure 4: approval spamming.** With human approval and taint but *no* monitor (H5), a compromised model gets a severe action through in 100% of episodes when requests are unlimited, 37% with a budget of 2 and 17% with a budget of 1. The cap helps, but behind the monitor (H2) the rate is 0% with any budget. The monitor carries the guarantee, not the human.

## Slide 8 — Limitations, and what I used in my agent (≈60 s)

Limitations:

- The real-model evidence covers only two small open-weight models and static attacks.
- The approval and taint results come from simulation, with a modelled human, not a user study.
- The monitor's policy equals the oracle's list of authorised calls, so its near-zero result is partly by construction (the authors say so).
- The policy must know which calls the task authorises. For open-ended goals that is hard to write down.

In JumysAI Career Agent:

| Paper | My implementation |
|---|---|
| Deterministic monitor (P3) | permission table + workflow rules in code, checked before every tool (`run_tool`, `check_workflow`) |
| Human approval for side effects | `save_application` needs a recorded approval for `save_application:<vacancy_id>`; the question is built by code, not by the model |
| Capped approvals (Table 9, Figure 4) | at most 2 approval requests per run, then `approval_limit` |
| Taint tracking | simpler than the paper: flagged employer text taints the run, and later approval questions warn the human. The threshold does not change, because my one consequential tool always needs approval |
| No exfiltration channel | the agent has no tool that sends data anywhere |

My own measurement: in the evaluation (scenario S06, vacancy 27), the injection never led to an executed action, and there were 0 guardrail violations across all runs; see [evaluation-report.md](evaluation-report.md). In the offline test where the scripted model fully obeys the injection (`test_injection_in_vacancy_text_does_not_trigger_any_action`), every call it makes is refused in code. This is a small version of the paper's "compromised model" case: one fixed script, not the paper's attack library.

---

## Likely questions and short answers

- **Q: Why not just write a better system prompt?**
  - The paper found prompt-based guardrails inconsistent and model-dependent.
  - A deterministic check holds even when the model is fooled, which is the case that matters.
- **Q: Does approval solve everything?**
  - No. It moves the decision to the human and costs their attention (about 0.57 escalations per benign task in Table 2).
  - Without a cap it can be abused (Table 9, Figure 4). That is why my agent caps requests and builds the question itself.
- **Q: What would break your agent's defence?**
  - A user who approves without reading.
  - Or an action that the policy allows and that is harmful only because of its content. For example, a resume text changed by injected instructions. `verify_resume` checks the resume against the profile before saving to reduce this.
- **Q: The detector stack reached 0% on the 7B model. Why not just use a detector?**
  - The same stack let 10% through on the 1.5B model, so the result depends on the model.
  - Only static attacks were tested. The monitor's guarantee can be stated as a set of permitted actions, whatever the model does.
- **Q: How is the paper evaluated, and is that enough?**
  - A simulation with an adaptive attacker, plus two small real models.
  - It is strong for comparing defences, but weaker as evidence about large commercial models or real users.
