"""Local web demo: the same agent as `career_agent run`, shown in a browser.

    python -m career_agent web            # then open http://127.0.0.1:8765

Standard library only. The server listens on 127.0.0.1, runs one agent at a time
in a background thread and keeps everything in memory. Nothing here changes the
safety rules: the run goes through run_agent exactly like the CLI, and the human
approval step is the browser's "Approve" / "Refuse" buttons instead of input().
"""

from __future__ import annotations

import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .agent import AgentLimits, run_agent
from .applications import ApplicationStore
from .approval import ApprovalRequest
from .config import ConfigError, load_settings
from .data import DataError, load_store
from .llm import ClaudeClient
from .permissions import DEFAULT_POLICY, ToolPolicy
from .registry import permission_table
from .state import AgentState, ToolEvent
from .trace import TraceError, Tracer, default_trace_path, format_trace, load_trace

PAGE = Path(__file__).with_name("web.html")
APPLICATIONS_FILE = "outbox/applications.jsonl"
MAX_GOAL_CHARS = 2000
ANSWER_TIMEOUT_SECONDS = 600  # no answer from the browser = refuse / no answer


class Run:
    """One agent run and the single question it may be waiting on."""

    def __init__(self, goal: str, read_only: bool):
        self.id = uuid.uuid4().hex[:8]
        self.goal = goal
        self.read_only = read_only
        self.state = AgentState()
        self.events: list[dict[str, Any]] = []
        self.pending: dict[str, Any] | None = None
        self.result: dict[str, Any] | None = None
        self.trace_path: str | None = None
        self._lock = threading.Lock()
        self._answered = threading.Event()
        self._answer: Any = None

    # ---- called from the agent thread
    def add_event(self, event: dict[str, Any]) -> None:
        with self._lock:
            self.events.append(event)

    def wait_for_answer(self, pending: dict[str, Any]) -> Any:
        with self._lock:
            self._answered.clear()
            self._answer = None
            self.pending = pending
        got = self._answered.wait(ANSWER_TIMEOUT_SECONDS)
        with self._lock:
            self.pending = None
            return self._answer if got else None

    # ---- called from the HTTP thread
    def answer(self, value: Any) -> bool:
        with self._lock:
            if self.pending is None:
                return False
            self._answer = value
        self._answered.set()
        return True

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "id": self.id,
                "goal": self.goal,
                "read_only": self.read_only,
                "events": list(self.events),
                "plan": [s.to_dict() for s in self.state.plan],
                "pending": self.pending,
                "done": self.result is not None,
                "result": self.result,
                "trace": self.trace_path,
            }


PERMISSION_OF = {row["tool"]: row["permission"] for row in permission_table()}
PERMISSION_OF.update({"update_plan": "control", "ask_user": "control"})


class Demo:
    def __init__(self, applications_path: str = APPLICATIONS_FILE):
        self.applications_path = applications_path
        self.current: Run | None = None
        self._lock = threading.Lock()

    def start(self, goal: str, read_only: bool) -> Run:
        with self._lock:
            if self.current and self.current.result is None:
                raise RuntimeError("an agent run is already in progress")
            run = Run(goal, read_only)
            self.current = run
        threading.Thread(target=self._execute, args=(run,), daemon=True).start()
        return run

    def _execute(self, run: Run) -> None:
        def on_event(event: ToolEvent) -> None:
            run.add_event({"kind": "tool", "step": event.step, "tool": event.tool,
                           "permission": PERMISSION_OF.get(event.tool, "?"),
                           "arguments": event.arguments, "status": event.status, "detail": event.detail})

        def ask(question: str) -> str | None:
            run.add_event({"kind": "question", "text": question})
            answer = run.wait_for_answer({"type": "question", "question": question})
            answer = (answer or "").strip() or None
            run.add_event({"kind": "answer", "text": answer or "(no answer)"})
            return answer

        def approve(request: ApprovalRequest) -> bool:
            run.add_event({"kind": "approval_request", "summary": request.summary,
                           "warnings": list(request.warnings)})
            approved = run.wait_for_answer({"type": "approval", "tool": request.tool,
                                            "summary": request.summary,
                                            "warnings": list(request.warnings)}) is True
            run.add_event({"kind": "approval_answer", "approved": approved})
            return approved

        try:
            settings = load_settings()
            client = ClaudeClient(settings)
            tracer = Tracer(default_trace_path(), secrets=(settings.api_key,))
            run.trace_path = str(tracer.path) if tracer.path else None
            policy = ToolPolicy.read_only() if run.read_only else DEFAULT_POLICY
            result = run_agent(run.goal, client, state=run.state, policy=policy, limits=AgentLimits(),
                               on_event=on_event, ask=ask, approve=approve,
                               applications=ApplicationStore(self.applications_path), tracer=tracer)
            run.result = {
                "answer": result.answer,
                "stop_reason": result.stop_reason,
                "outcome": result.outcome,
                "error": result.error,
                "warnings": result.warnings,
                "steps": result.steps,
                "tool_calls": result.tool_calls,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "resumes": list(result.state.resumes),
                "learning_plans": list(result.state.learning_plans),
                "applications": list(result.state.applications),
            }
        except (ConfigError, DataError) as exc:
            run.result = {"answer": "", "stop_reason": "config_error", "outcome": "failed",
                          "error": str(exc), "warnings": []}
        except Exception as exc:  # show the failure in the page instead of a dead spinner
            run.result = {"answer": "", "stop_reason": "crash", "outcome": "failed",
                          "error": f"{type(exc).__name__}: {exc}", "warnings": []}

    def applications(self) -> list[dict[str, Any]]:
        return ApplicationStore(self.applications_path).load()

    def clear_applications(self) -> None:
        path = Path(self.applications_path)
        if path.exists():
            path.unlink()


def _profile() -> dict[str, Any]:
    p = load_store().profile
    return {
        "name": p.name,
        "confirmed": sorted(p.confirmed_skills),
        "unconfirmed": sorted(s.name for s in p.skills if not s.confirmed),
    }


def make_handler(demo: Demo) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:  # keep the terminal quiet
            pass

        def _send(self, code: int, body: bytes, content_type: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data: Any, code: int = 200) -> None:
            self._send(code, json.dumps(data, ensure_ascii=False, default=str).encode("utf-8"),
                       "application/json; charset=utf-8")

        def _body(self) -> dict[str, Any]:
            length = min(int(self.headers.get("Content-Length") or 0), 100_000)
            try:
                data = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                return {}
            return data if isinstance(data, dict) else {}

        def do_GET(self) -> None:
            path = self.path.split("?")[0]
            if path == "/":
                self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif path == "/api/state":
                self._json(demo.current.snapshot() if demo.current else None)
            elif path == "/api/tools":
                self._json(permission_table())
            elif path == "/api/profile":
                self._json(_profile())
            elif path == "/api/applications":
                self._json(demo.applications())
            elif path == "/api/trace":
                run = demo.current
                if not run or not run.trace_path:
                    self._json({"lines": []})
                    return
                try:
                    self._json({"path": run.trace_path, "lines": format_trace(load_trace(run.trace_path))})
                except TraceError as exc:
                    self._json({"lines": [f"trace error: {exc}"]})
            else:
                self._json({"error": "not found"}, 404)

        def do_POST(self) -> None:
            path = self.path.split("?")[0]
            body = self._body()
            if path == "/api/run":
                goal = str(body.get("goal", "")).strip()
                if not goal or len(goal) > MAX_GOAL_CHARS:
                    self._json({"error": f"the goal must be 1-{MAX_GOAL_CHARS} characters"}, 400)
                    return
                try:
                    run = demo.start(goal, bool(body.get("read_only")))
                except RuntimeError as exc:
                    self._json({"error": str(exc)}, 409)
                    return
                self._json({"id": run.id})
            elif path == "/api/answer":
                run = demo.current
                ok = bool(run and run.answer(body.get("value")))
                self._json({"ok": ok}, 200 if ok else 409)
            elif path == "/api/applications/clear":
                demo.clear_applications()
                self._json({"ok": True})
            else:
                self._json({"error": "not found"}, 404)

    return Handler


def serve(port: int = 8765) -> int:
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(Demo()))
    print(f"JumysAI demo: http://127.0.0.1:{port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
