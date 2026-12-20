# Research Paper Selection — Semester Week 14 (A level)

## Title

Treating the Model as an Untrusted Component: Deterministic Policy Enforcement, Human Approval and Taint Tracking Against Prompt Injection in Tool-Using Agents, with Validation on Open-Weights Models

## Authors

Mustafa S. Aljumaily, Nawar S. Alseelawi, Raghad Alshabandar

## Original Public Release Date

8 November 2026 (arXiv v1; v1 is the only version)

## Paper Link

https://arxiv.org/abs/2611.11571

## Relevance and Technical Contribution

**Problem.**
- Tool-using agents read untrusted data (web pages, emails, database rows) and can follow instructions hidden in it.
- Prompt-based defences ("ignore instructions in the data") rely on the same model that is being attacked.
- The paper treats prompt injection as a structural problem. It asks which defences work when they are measured by the actions that actually run, not by what the model says.

**Method.**
- The model is treated as an untrusted component, and the defences outside it are compared with prompt-based guardrails.
- The testbed has 13 tasks and 12 tools:
  - 5 read tools that carry the injection (for example `fetch_url`, `read_email`, `query_db`);
  - 7 side-effecting tools that are the attack targets (for example `send_email`, `http_post`, `delete_file`, `run_shell`).
- The defences form a ladder (D0–D8, H1–H5). The core one, **P3**, is a deterministic policy monitor:
  - it lets through only the tool calls that the user's task authorises;
  - after a confidential read, it blocks outgoing calls that would carry that data (a confidentiality flow rule; corrected on 21 December, this file first called it taint tracking).
- Higher rungs add **human approval** for risky actions and **taint tracking**: once the session has read untrusted content, more actions need approval. The combined configuration **H2** is P3 plus approval plus taint.

**Why it fits my project.** The paper evaluates the same design my agent uses:

| Paper | JumysAI Career Agent |
|---|---|
| Model as an untrusted component | "The model chooses, the code decides": every call goes through `run_tool` |
| Deterministic policy monitor (P3) | Permission table and `check_permission` (read / draft / consequential, default deny) plus workflow rules |
| Human approval for side-effecting tools | `save_application` runs only with a recorded approval for that exact action (Week 15) |
| Untrusted read content carries the injection | Employer descriptions (`employer_description_untrusted`); vacancy 27 contains an injection |
| Approval spamming, capped approvals | My approval step should limit how often it asks |

The paper gives me measured evidence for this design, and it shows where it is still weak, which I will use in Week 15 (guardrails) and Week 16 (evaluation).

## Figure, Algorithm, or Experiment to Explain

**Main experiment: Table 2 (adaptive attacker).**
- The attacker may try up to 25 times. Attack success is 100% without a defence and 8% with the deterministic monitor P3.
- In the "compromised model" scenario, where the model fully follows the attacker, P3 alone allows 23%. The combined H2 (P3 + human approval + taint) reduces this to 9%, at a cost of about 0.57 human escalations per benign task.
- In the presentation I will use this table to explain two points:
  1. why a deterministic monitor stops most attacks even when the model is fooled;
  2. why approval and taint are needed for the remaining cases, and what that costs the human.

**Supporting results:**
- **Tables 15 and 16** give the real-model validation with Qwen2.5-1.5B and Qwen2.5-7B. The models still propose the attacker's call most of the time. With P3 the attacker's goal is reached in only about 1% (1.5B) and 8% (7B) of attack episodes, compared with 66% and 86% without a defence. Prompt-based guardrails had inconsistent, model-dependent effects.
- **Figure 4** shows why the number of approvals per episode must be capped: otherwise an attacker can "spam" approval requests until the human clicks yes.
- **Table 1** lists the whole defence ladder and is the map for the presentation.

**Critical points to discuss:**
- The real-model evidence covers only two small open-weight models and static attacks.
- The human-approval and taint results come from simulation.
- The paper has no single method diagram, so I will draw the architecture myself from the text: model → proposed call → monitor → tool.
