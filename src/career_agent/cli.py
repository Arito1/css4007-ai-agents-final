"""Command-line entry point.

    python -m career_agent run "Find me a junior data analyst job in Almaty"   # agent with tools
    python -m career_agent run --read-only "..."                               # read tools only
    python -m career_agent run --no-input "..."                                # never wait for answers
    python -m career_agent tools                                               # tools and permissions
    python -m career_agent ask "What skills does a data analyst need?"         # one plain request
"""

from __future__ import annotations

import argparse
import json
import sys

from .agent import AgentLimits, run_agent
from .config import ConfigError, load_settings
from .data import DataError
from .llm import ClaudeClient, LLMError
from .permissions import DEFAULT_POLICY, ToolPolicy
from .registry import permission_table
from .state import ToolEvent

SYSTEM_PROMPT = (
    "You are JumysAI Career Agent, a career assistant for job seekers in Kazakhstan. "
    "Answer briefly and concretely. If you are not sure about a fact (salaries, "
    "specific companies), say so instead of guessing. Answer in the user's language."
)

MAX_QUESTION_CHARS = 2000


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
        client = client or ClaudeClient(load_settings())
        result = run_agent(goal, client, policy=policy, limits=limits, on_event=_print_event,
                           ask=_ask_in_terminal if interactive else None)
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
    drafts = list(result.state.learning_plans) + list(result.state.resumes)
    print(
        f"\n[stop={result.stop_reason} steps={result.steps} tool_calls={result.tool_calls} "
        f"drafts={','.join(drafts) or '-'} input_tokens={result.input_tokens} "
        f"output_tokens={result.output_tokens}]",
        file=sys.stderr,
    )
    return 0 if result.stop_reason == "completed" else 1


def show_tools() -> int:
    for row in permission_table():
        print(f"{row['tool']:<20} {row['permission']:<14} {row['implemented']:<8} {row['operations']}")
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
    run_parser.add_argument("--no-input", action="store_true",
                            help="never wait for the user; stop if the agent has a question")
    sub.add_parser("tools", help="list tools and their permission levels")
    args = parser.parse_args(argv)

    if args.command == "ask":
        return ask(args.question)
    if args.command == "run":
        if not (1 <= args.max_steps <= 20 and 1 <= args.max_tool_calls <= 40):
            print("Error: --max-steps must be 1-20 and --max-tool-calls 1-40.", file=sys.stderr)
            return 2
        limits = AgentLimits(max_steps=args.max_steps, max_tool_calls=args.max_tool_calls)
        interactive = sys.stdin.isatty() and not args.no_input
        return run(args.goal, read_only=args.read_only, interactive=interactive, limits=limits)
    if args.command == "tools":
        return show_tools()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
