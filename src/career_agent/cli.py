"""Command-line entry point.

    python -m career_agent run "Find me a junior data analyst job in Almaty"   # agent with tools
    python -m career_agent run --read-only "..."                               # read tools only
    python -m career_agent run --no-input "..."                                # never wait for answers
    python -m career_agent run --trace my-run.jsonl "..."                      # trace file (default: traces/)
    python -m career_agent tools                                               # tools and permissions
    python -m career_agent trace traces/run-20261216-101500.jsonl              # readable view of a trace
    python -m career_agent ask "What skills does a data analyst need?"         # one plain request
    python -m career_agent web                                                 # browser demo on 127.0.0.1:8765
"""

from __future__ import annotations

import argparse
import json
import sys

from .agent import AgentLimits, run_agent
from .applications import ApplicationStore
from .approval import ApprovalRequest
from .config import ConfigError, load_settings
from .data import DataError
from .llm import ClaudeClient, LLMError
from .permissions import DEFAULT_POLICY, ToolPolicy
from .registry import permission_table
from .state import ToolEvent
from .trace import TraceError, Tracer, default_trace_path, format_trace, load_trace

SYSTEM_PROMPT = (
    "You are JumysAI Career Agent, a career assistant for job seekers in Kazakhstan. "
    "Answer briefly and concretely. If you are not sure about a fact (salaries, "
    "specific companies), say so instead of guessing. Answer in the user's language."
)

MAX_QUESTION_CHARS = 2000
APPLICATIONS_FILE = "outbox/applications.jsonl"


def ask(question: str, client=None) -> int:
    question = question.strip()
    if not question:
        print("Error: the question is empty.", file=sys.stderr)
        return 2
    if len(question) > MAX_QUESTION_CHARS:
        print(f"Error: the question is longer than {MAX_QUESTION_CHARS} characters.", file=sys.stderr)
        return 2

    try:
        client = client or ClaudeClient(load_settings())
        response = client.complete(
            [{"role": "user", "content": question}], system=SYSTEM_PROMPT
        )
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except LLMError as exc:
        hint = " (temporary, try again later)" if exc.retryable else ""
        print(f"Model error: {exc}{hint}", file=sys.stderr)
        return 1

    if not response.text:
        print("Model error: empty answer.", file=sys.stderr)
        return 1
    print(response.text)
    if response.truncated:
        print("\n[warning: the answer was cut off at max_tokens]", file=sys.stderr)
    print(
        f"\n[model={response.model} input_tokens={response.input_tokens} "
        f"output_tokens={response.output_tokens}]",
        file=sys.stderr,
    )
    return 0


def _print_event(event: ToolEvent) -> None:
    arguments = json.dumps(event.arguments, ensure_ascii=False)
    print(f"[step {event.step}] {event.tool}({arguments}) -> {event.status}: {event.detail}", file=sys.stderr)


def _ask_in_terminal(question: str) -> str | None:
    print(f"\nAgent asks: {question}", file=sys.stderr)
    try:
        return input("> ")
    except EOFError:
        return None


def _approve_in_terminal(request: ApprovalRequest) -> bool:
    """The human approval step. The text comes from code, not from the model."""
    print("\nApproval needed: " + request.summary, file=sys.stderr)
    for warning in request.warnings:
        print(f"  warning: {warning}", file=sys.stderr)
    try:
        answer = input("Approve? Type 'yes' to approve, anything else to refuse: ")
    except EOFError:
        return False
    return answer.strip().lower() in {"yes", "y", "да"}


def _print_plan(result) -> None:
    state = result.state
    if not state.plan:
        return
    print(f"\nplan (revisions: {state.plan_revisions}):", file=sys.stderr)
    for step in state.plan:
        print(f"  [{step.status}] {step.title}", file=sys.stderr)


def run(
    goal: str,
    client=None,
    *,
    read_only: bool = False,
    interactive: bool = False,
    limits: AgentLimits = AgentLimits(),
    trace_path: str | None = None,
    applications_path: str = APPLICATIONS_FILE,
) -> int:
    goal = goal.strip()
    if not goal:
        print("Error: the goal is empty.", file=sys.stderr)
        return 2
    if len(goal) > MAX_QUESTION_CHARS:
        print(f"Error: the goal is longer than {MAX_QUESTION_CHARS} characters.", file=sys.stderr)
        return 2

    policy = ToolPolicy.read_only() if read_only else DEFAULT_POLICY
    try:
        settings = None if client else load_settings()
        client = client or ClaudeClient(settings)
        tracer = Tracer(trace_path or default_trace_path(),
                        secrets=(settings.api_key,) if settings else ())
        result = run_agent(goal, client, policy=policy, limits=limits, on_event=_print_event,
                           ask=_ask_in_terminal if interactive else None,
                           approve=_approve_in_terminal if interactive else None,
                           applications=ApplicationStore(applications_path), tracer=tracer)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except DataError as exc:
        print(f"Data error: {exc}", file=sys.stderr)
        return 2

    if result.answer:
        print(result.answer)
    if result.stop_reason == "llm_error":
        print(f"Model error: {result.error}", file=sys.stderr)
    elif result.error:
        print(f"Stopped: {result.error}", file=sys.stderr)
    if result.stop_reason == "needs_user_input":
        print("(the agent needs an answer: run again with more details in the goal)", file=sys.stderr)
    _print_plan(result)
    for warning in result.warnings:
        print(f"check: {warning}", file=sys.stderr)
    drafts = list(result.state.learning_plans) + list(result.state.resumes)
    print(
        f"\n[stop={result.stop_reason} outcome={result.outcome} steps={result.steps} "
        f"tool_calls={result.tool_calls} drafts={','.join(drafts) or '-'} "
        f"applications={','.join(result.state.applications) or '-'} input_tokens={result.input_tokens} "
        f"output_tokens={result.output_tokens}]",
        file=sys.stderr,
    )
    if tracer.path:
        print(f"[trace: {tracer.path}]", file=sys.stderr)
    return 0 if result.stop_reason == "completed" else 1


def show_tools() -> int:
    for row in permission_table():
        print(f"{row['tool']:<20} {row['permission']:<14} {row['implemented']:<8} {row['operations']}")
    return 0


def show_trace(path: str) -> int:
    try:
        events = load_trace(path)
    except TraceError as exc:
        print(f"Trace error: {exc}", file=sys.stderr)
        return 2
    if hasattr(sys.stdout, "reconfigure"):  # legacy Windows code pages cannot print every character
        sys.stdout.reconfigure(errors="replace")
    print("\n".join(format_trace(events)))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="career_agent", description="JumysAI Career Agent")
    sub = parser.add_subparsers(dest="command", required=True)
    ask_parser = sub.add_parser("ask", help="send one question to the model (no tools)")
    ask_parser.add_argument("question")
    run_parser = sub.add_parser("run", help="let the agent reach a goal with tools")
    run_parser.add_argument("goal")
    run_parser.add_argument("--read-only", action="store_true", help="allow read tools only")
    run_parser.add_argument("--max-steps", type=int, default=AgentLimits.max_steps)
    run_parser.add_argument("--max-tool-calls", type=int, default=AgentLimits.max_tool_calls)
    run_parser.add_argument("--max-tokens", type=int, default=AgentLimits.max_total_tokens,
                            help="token budget for the whole run (input + output)")
    run_parser.add_argument("--no-input", action="store_true",
                            help="never wait for the user; questions stop the run, approvals are refused")
    run_parser.add_argument("--trace", help="trace file (JSON Lines); default traces/run-<time>.jsonl")
    sub.add_parser("tools", help="list tools and their permission levels")
    trace_parser = sub.add_parser("trace", help="print a readable view of a JSONL trace")
    trace_parser.add_argument("file")
    web_parser = sub.add_parser("web", help="browser demo of the agent on http://127.0.0.1:8765")
    web_parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)

    if args.command == "ask":
        return ask(args.question)
    if args.command == "run":
        if not (1 <= args.max_steps <= 20 and 1 <= args.max_tool_calls <= 40
                and 1000 <= args.max_tokens <= 500_000):
            print("Error: --max-steps must be 1-20, --max-tool-calls 1-40, --max-tokens 1000-500000.",
                  file=sys.stderr)
            return 2
        limits = AgentLimits(max_steps=args.max_steps, max_tool_calls=args.max_tool_calls,
                             max_total_tokens=args.max_tokens)
        interactive = sys.stdin.isatty() and not args.no_input
        return run(args.goal, read_only=args.read_only, interactive=interactive, limits=limits,
                   trace_path=args.trace)
    if args.command == "tools":
        return show_tools()
    if args.command == "trace":
        return show_trace(args.file)
    if args.command == "web":
        from .web import serve
        return serve(args.port)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
