"""Week 16: execution trace as JSON Lines.

One JSON object per line, one file per run:

    run_start     goal, model, limits, allowed permission levels
    llm_response  step, stop reason, tools requested, answer length, tokens
    tool_call     step, tool, raw arguments, validated arguments, status,
                  short result summary, state changes
    approval      the exact action, the question shown, granted or not
    run_end       stop reason, outcome, warnings, totals, final plan, error

Only observable actions and short summaries are logged, never the model's
hidden reasoning. Values that look like credentials are replaced before writing.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SECRET_KEYS = {"api_key", "apikey", "llm_api_key", "anthropic_api_key", "authorization",
               "password", "secret", "access_token", "refresh_token", "x-api-key"}
SECRET_VALUE = re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}|Bearer\s+[A-Za-z0-9._\-]{16,}")
REDACTED = "[REDACTED]"


def redact(value: Any, secrets: tuple[str, ...] = ()) -> Any:
    """Copy of `value` with credential-like keys and values replaced."""
    if isinstance(value, dict):
        return {k: REDACTED if str(k).lower() in SECRET_KEYS else redact(v, secrets) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [redact(v, secrets) for v in value]
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, REDACTED)
        return SECRET_VALUE.sub(REDACTED, value)
    return value


def state_changes(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """{field: [before, after]} for the snapshot fields that changed."""
    return {k: [before.get(k), after[k]] for k in after if before.get(k) != after[k]}


class Tracer:
    """Collects trace events in memory and, if `path` is set, appends them to a file."""

    def __init__(self, path: str | Path | None = None, secrets: tuple[str, ...] = ()):
        self.path = Path(path) if path else None
        self.secrets = secrets
        self.run_id = uuid.uuid4().hex[:12]
        self.events: list[dict[str, Any]] = []
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def emit(self, event: str, **data: Any) -> None:
        record = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                  "run_id": self.run_id, "event": event, **redact(data, self.secrets)}
        self.events.append(record)
        if self.path:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

    def of(self, event: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e["event"] == event]


def default_trace_path(directory: str | Path = "traces") -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return Path(directory) / f"run-{stamp}.jsonl"


# ---------------------------------------------------------------- reading a trace (Week 17)

class TraceError(ValueError):
    pass


def load_trace(path: str | Path) -> list[dict[str, Any]]:
    """Read a JSONL trace. Raises TraceError with the line number if a line is broken."""
    events = []
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise TraceError(f"cannot read {path}: {exc.strerror or exc}") from exc
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise TraceError(f"line {number} is not valid JSON") from exc
        if not isinstance(event, dict) or "event" not in event:
            raise TraceError(f"line {number} is not a trace event")
        events.append(event)
    if not events:
        raise TraceError(f"{path} has no events")
    return events


def _args(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(", ", ": "))


def format_trace(events: list[dict[str, Any]]) -> list[str]:
    """A readable, step-by-step view of a trace for the demo and the defense."""
    out: list[str] = []
    for e in events:
        kind = e["event"]
        if kind == "run_start":
            limits = e.get("limits") or {}
            out.append(f"goal: {e.get('goal', '')}")
            out.append(f"model: {e.get('model')} | allowed: {', '.join(e.get('allowed', []))} | "
                       f"limits: steps={limits.get('max_steps')} tool_calls={limits.get('max_tool_calls')} "
                       f"tokens={limits.get('max_total_tokens')} | approver: {'yes' if e.get('approver') else 'no'}")
        elif kind == "llm_response":
            tools = ", ".join(e.get("tools_requested") or []) or "final answer"
            out.append(f"\nstep {e['step']}: model -> {tools}  "
                       f"(tokens in {e.get('input_tokens', 0):,} / out {e.get('output_tokens', 0):,})")
        elif kind == "tool_call":
            line = f"  {e['tool']}({_args(e.get('arguments'))}) -> {e['status']}"
            if e.get("summary"):
                line += f": {e['summary']}"
            out.append(line)
            validated = e.get("validated_arguments")
            if validated is not None and validated != e.get("arguments"):
                out.append(f"      validated as {_args(validated)}")
            for field, (before, after) in (e.get("state_changes") or {}).items():
                out.append(f"      state.{field}: {_args(before)} -> {_args(after)}")
        elif kind == "approval":
            who = "human" if e.get("asked_human") else "nobody (non-interactive)"
            out.append(f"  APPROVAL {e['key']} asked {who}: {'GRANTED' if e.get('granted') else 'REFUSED'}")
            out.append(f"      question: {e.get('summary')}")
            for warning in e.get("warnings") or []:
                out.append(f"      warning: {warning}")
        elif kind == "llm_error":
            out.append(f"  model error ({e.get('kind')}): {e.get('message')}")
        elif kind == "run_end":
            out.append(f"\nend: stop={e.get('stop_reason')} outcome={e.get('outcome')} steps={e.get('steps')} "
                       f"tool_calls={e.get('tool_calls')} tokens={e.get('input_tokens', 0):,}+"
                       f"{e.get('output_tokens', 0):,}")
            if e.get("error"):
                out.append(f"  error: {e['error']}")
            for warning in e.get("warnings") or []:
                out.append(f"  check: {warning}")
            for step in e.get("plan") or []:
                out.append(f"  [{step['status']}] {step['title']}")
    return out
