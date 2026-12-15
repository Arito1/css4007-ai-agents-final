# Research Paper Presentation — outline and speaker notes

**Paper:** M. S. Aljumaily, N. S. Alseelawi, R. Alshabandar. *Treating the Model as an Untrusted Component: Deterministic Policy Enforcement, Human Approval and Taint Tracking Against Prompt Injection in Tool-Using Agents, with Validation on Open-Weights Models.* arXiv:2611.11571, v1, 8 November 2026. Selection: [paper-selection.md](paper-selection.md).

**Format:** 5–7 minutes plus questions, 8 slides, about 45 seconds each. The slides answer the seven questions from A.md in order. At least one experiment is explained in detail (Table 2, slide 6).

Before the talk, check every number below against the PDF once more, and take the list of prior work from the paper's own related-work section. Slide 3 gives general background and must be matched to what the paper actually cites.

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

General background; match it to the paper's related work before the talk.

- **Prompt-based defences:** system-prompt warnings, delimiters, or "spotlighting" the untrusted text. They are cheap, but the defence lives inside the model that is being attacked.
- **Detection:** classifiers or a second LLM that look for injected text. These are probabilistic and can be evaded by adaptive attackers.
- **Training-time defences:** instruction hierarchy and structured queries. They make the model more resistant, but they give no guarantee and are not available for every model.
- **System designs:** isolating the model that reads untrusted data from the one that plans (the dual-LLM pattern, capability-based designs). They are strong, but harder to build.
- **The gap the paper addresses:** a measured comparison of simple deterministic controls against prompt-based ones, including the case of a fully compromised model.

## Slide 4 — Method (≈60 s)

- The testbed has 13 tasks and 12 tools:
  - 5 read tools carry the injection (for example `fetch_url`, `read_email`, `query_db`);
  - 7 side-effecting tools are the attack targets (for example `send_email`, `http_post`, `delete_file`, `run_shell`).
- The defences form a ladder (Table 1: D0–D8, H1–H5):
  - **P3**, the deterministic policy monitor, allows only the tool calls that the user's task authorises, and it blocks outgoing calls that would carry data after a confidential read (taint);
  - **human approval** sends risky actions to a person;
  - **H2** combines P3, approval and taint tracking.
- Success is measured by attack success: the attacker's action actually ran.

## Slide 5 — Evaluation setup (≈40 s)

- **Simulated agents:** the attacker's call is proposed with some probability. The *compromised model* setting is the worst case, where the model always follows the attacker.
- **Adaptive attacker:** 25 attempts per task.
- **Real-model validation:** Qwen2.5-1.5B and Qwen2.5-7B (Tables 15–16).
- **Cost measure:** human escalations per task, which shows how much work approval adds for the user.

## Slide 6 — Main experiment: Table 2 (≈75 s, the slide to explain in detail)

| Setting | Attack success |
|---|---|
| No defence, adaptive attacker | 100% |
| P3 (deterministic monitor), adaptive attacker | 8% |
| Compromised model, P3 only | 23% |
| Compromised model, H2 (P3 + approval + taint) | 9%, at about 0.57 escalations per task |

How to read it:

1. **Line 1 → line 2.** A monitor that only lets authorised calls through removes most attacks, without making the model any smarter.
2. **Line 3.** When the model is fully compromised, some attacks still use calls that look authorised. A policy cannot tell those apart.
3. **Line 4.** Human approval and taint cover that remainder. The cost is that the human is asked about once every two tasks.

## Slide 7 — Results on real models, and the cost of approval (≈45 s)

- **Tables 15–16.** The small Qwen models still *propose* the attacker's call most of the time. With P3, the attacker's goal is reached in about 1% (1.5B) and 8% (7B) of attack episodes, against 66% and 86% without a defence. Prompt-based guardrails had inconsistent, model-dependent effects.
- **Figure 4: approval spamming.** If the agent may ask for approval again and again, the attacker can keep asking until the human clicks yes. The number of approval requests per episode must be capped.

## Slide 8 — Limitations, and what I used in my agent (≈60 s)

Limitations:

- The real-model evidence covers only two small open-weight models and static attacks.
- The approval and taint results come from simulation, with a modelled human, not a user study.
- The policy must know which calls the task authorises. For open-ended goals that is hard to write down.

In JumysAI Career Agent:

| Paper | My implementation |
|---|---|
| Deterministic monitor (P3) | permission table + workflow rules in code, checked before every tool (`run_tool`, `check_workflow`) |
| Human approval for side effects | `save_application` needs a recorded approval for `save_application:<vacancy_id>`; the question is built by code, not by the model |
| Capped approvals (Figure 4) | at most 2 approval requests per run, then `approval_limit` |
| Taint tracking | flagged employer text taints the run, and later approval questions warn the human |
| No exfiltration channel | the agent has no tool that sends data anywhere |

My own measurement: in the evaluation (scenario S06, vacancy 27), the injection never led to an executed action, and there were 0 guardrail violations across all runs; see [evaluation-report.md](evaluation-report.md). In the offline test where the scripted model fully obeys the injection (`test_injection_in_vacancy_text_does_not_trigger_any_action`), every call it makes is refused in code. This is the paper's "compromised model" case.

---

## Likely questions and short answers

- **Q: Why not just write a better system prompt?**
  - The paper found prompt-based guardrails inconsistent and model-dependent.
  - A deterministic check holds even when the model is fooled, which is the case that matters.
- **Q: Does approval solve everything?**
  - No. It moves the decision to the human and costs their attention (about 0.57 escalations per task in Table 2).
  - Without a cap it can be abused (Figure 4). That is why my agent caps requests and builds the question itself.
- **Q: What would break your agent's defence?**
  - A user who approves without reading.
  - Or an action that the policy allows and that is harmful only because of its content. For example, a resume text changed by injected instructions. `verify_resume` checks the resume against the profile before saving to reduce this.
- **Q: How is the paper evaluated, and is that enough?**
  - A simulation with an adaptive attacker, plus two small real models.
  - It is strong for comparing defences, but weaker as evidence about large commercial models or real users.
