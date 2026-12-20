"""Local application list: the one place where the agent has a lasting effect.

`save_application` (a consequential tool) writes here, and only after a human
approved that exact action. Records are appended to a JSON Lines file (or kept
in memory when no path is given, as in tests). After writing, the store reads
the file back to confirm the record is really there before the tool reports
success (output verification).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class ApplicationStoreError(RuntimeError):
    pass


class ApplicationStore:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else None
        self._memory: list[dict[str, Any]] = []

    def load(self) -> list[dict[str, Any]]:
        if self.path is None:
            return list(self._memory)
        if not self.path.exists():
            return []
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
            return [json.loads(line) for line in lines if line.strip()]
        except (OSError, ValueError) as exc:
            raise ApplicationStoreError(f"the application list {self.path} cannot be read: {exc}") from exc

    def find(self, vacancy_id: int) -> dict[str, Any] | None:
        """The saved application for a vacancy, from this run or any earlier one."""
        return next((r for r in self.load() if r.get("vacancy_id") == vacancy_id), None)

    def next_id(self) -> str:
        """Ids continue across runs: every run used to start again at app-1."""
        return f"app-{len(self.load()) + 1}"

    def save(self, record: dict[str, Any]) -> dict[str, Any]:
        """Append a record and confirm it can be read back. Returns the stored record."""
        record = {**record, "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        if self.path is None:
            self._memory.append(record)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        stored = [r for r in self.load() if r.get("application_id") == record["application_id"]
                  and r.get("saved_at") == record["saved_at"]]
        if not stored:
            raise ApplicationStoreError("the application was written but could not be read back")
        return stored[-1]
