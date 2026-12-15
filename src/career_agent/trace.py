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
