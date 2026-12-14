"""ShellRuntime — singleton wrapper around ApexOrchestrator for the shell.

Three responsibilities:

  1. **Job queue**  — exactly one job at a time. New submissions while busy
     return ``accepted=False`` with a clear ``reason``; the tray + web UI
     surface that to the user. We deliberately do NOT silently queue —
     APEX takes a browser + a model budget, so "running two at once" is
     almost never what the user wants.
  2. **Status** — IDLE / RUNNING / STOPPING, plus the current job id and
     a small ring of recent jobs (id, kind, value, verdict, durations).
  3. **Live log fan-out** — a logging handler captures every APEX log
     record and pushes it to per-listener deques. The web UI's SSE stream
     drains those deques in real time so the user can watch APEX think.

Threading model
---------------
  * Background **WORKER** thread is started in ``ShellRuntime.start()``
    and runs forever; it blocks on a ``queue.Queue`` of pending jobs.
  * ``submit_job`` is called from any thread (tray menu callback,
    FastAPI request handler, hotkey popup).
  * ``stop()`` flips a flag the worker observes between jobs; it does
    NOT abort an in-flight job (Selenium + Anthropic calls are not
    cleanly cancelable, and yanking them mid-flight corrupts state).

Why a singleton
---------------
Every surface — tray, web UI, hotkey popup — needs the SAME orchestrator
and history. A module-level singleton via ``get_runtime()`` is the
simplest way to share state across pystray, uvicorn, and click commands.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Deque, Dict, List, Optional

from apex.utils.logger import get_logger


# Job kinds the shell accepts. Anything else is rejected before the worker sees it.
JOB_KIND_TC = "tc"          # value = test case id
JOB_KIND_GOAL = "goal"      # value = plain-English goal text
JOB_KIND_DB = "db"          # value = "template|query_name" or "template|SQL"
_VALID_KINDS = {JOB_KIND_TC, JOB_KIND_GOAL, JOB_KIND_DB}

# Status values surfaced to the UI. Keep stable — the web UI checks strings.
STATUS_IDLE = "idle"
STATUS_RUNNING = "running"
STATUS_STOPPING = "stopping"

HISTORY_LIMIT = 50
LOG_RING_SIZE = 600  # ~ last 10 minutes of chatty logs


@dataclass
class Job:
    """One unit of work the shell is asked to perform."""

    id: str
    kind: str
    value: str
    submitted_at: str
    started_at: str = ""
    finished_at: str = ""
    status: str = "pending"           # pending | running | done | failed | refused
    verdict: str = ""                 # short human summary of outcome
    error: str = ""
    artifacts: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "value": self.value,
            "submitted_at": self.submitted_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "status": self.status,
            "verdict": self.verdict,
            "error": self.error,
            "artifacts": dict(self.artifacts),
        }


@dataclass
class _LogRecord:
    ts: float
    level: str
    name: str
    message: str

    def to_dict(self) -> Dict[str, Any]:
        return {"ts": self.ts, "level": self.level, "name": self.name, "message": self.message}


_NOISE_LOGGER_PREFIXES = (
    "comtypes",       # pyttsx3's COM cache spam on first init
    "pyttsx3",
    "urllib3",        # connection pool chatter
    "asyncio",
    "selenium.webdriver.remote.remote_connection",   # method/url chatter
    "PIL",
    "matplotlib",
)


class _ShellLogHandler(logging.Handler):
    """Captures APEX log records into the runtime's fan-out deques.

    Third-party noise (comtypes, urllib3, selenium's remote-connection
    chatter, etc.) is filtered out so the dashboard's Activity Stream
    shows only what APEX itself is doing. WARNINGs and ERRORs from those
    libraries STILL get through — we only drop INFO/DEBUG noise.
    """

    def __init__(self, runtime: "ShellRuntime") -> None:
        super().__init__(level=logging.INFO)
        self._runtime = runtime

    def emit(self, record: logging.LogRecord) -> None:
        try:
            name = record.name or ""
            # Drop low-severity noise from known-chatty libraries; keep
            # WARNING/ERROR/CRITICAL even from those libraries because
            # silencing them would hide real problems.
            if (
                record.levelno < logging.WARNING
                and name
                and any(name.startswith(p) for p in _NOISE_LOGGER_PREFIXES)
            ):
                return
            entry = _LogRecord(
                ts=record.created,
                level=record.levelname,
                name=name,
                message=self.format(record) if self.formatter else record.getMessage(),
            )
        except Exception:
            return
        self._runtime._publish_log(entry)


class ShellRuntime:
    """Singleton — call ``get_runtime()`` rather than constructing directly."""

    def __init__(self) -> None:
        self.log = get_logger("SHELL")
        self._lock = threading.RLock()
        self._status = STATUS_IDLE
        self._queue: "queue.Queue[Optional[Job]]" = queue.Queue()
        self._history: Deque[Job] = deque(maxlen=HISTORY_LIMIT)
        self._current: Optional[Job] = None
        self._stop_flag = threading.Event()
        self._started = False

        # Live log fan-out
        self._log_ring: Deque[_LogRecord] = deque(maxlen=LOG_RING_SIZE)
        # SSE listeners — each holds a small queue we push into; bounded so a
        # disconnected client can't grow unbounded.
        self._listeners: List["queue.Queue[_LogRecord]"] = []

        # Lazy — orchestrator import is heavy (chromadb, sentence-transformers,
        # selenium, etc). We build it on first job, not at shell launch, so
        # the tray icon appears in <1s instead of ~20s.
        self._orchestrator = None  # type: ignore[assignment]
        self._orchestrator_lock = threading.Lock()

        # Current test case — populated by the orchestrator when a TC is
        # resolved (fixture / TFS / synthesis). The dashboard's Test Case
        # Steps panel reads this so the audience can SEE the steps APEX
        # is about to execute, and where they came from.
        self._current_test_case: Optional[Dict[str, Any]] = None

        # Current generated Java — populated by the CoderAgent after the
        # script is written, and re-populated by the Code Review Panel
        # after a refactor. Powers the dashboard's "Live Script" panel
        # so the audience watches APEX's Java materialise + get refactored.
        self._current_script: Optional[Dict[str, Any]] = None

        # Attach the log handler to the APEX root logger.
        self._attach_log_handler()

    # ─────────────────────────────────────────────────────────────────────
    # Lifecycle
    # ─────────────────────────────────────────────────────────────────────
    def start(self) -> None:
        """Idempotent. Starts the worker thread."""
        with self._lock:
            if self._started:
                return
            self._started = True
        t = threading.Thread(target=self._worker_loop, name="apex-shell-worker", daemon=True)
        t.start()
        self.log.info("Shell runtime started; worker thread alive")

    def stop(self) -> None:
        """Signal the worker to exit after the current job. Does NOT kill mid-job."""
        self._stop_flag.set()
        # Push a sentinel so the worker wakes from queue.get().
        self._queue.put(None)
        self.log.info("Shell runtime stop requested (current job will finish first)")

    # ─────────────────────────────────────────────────────────────────────
    # Submission API
    # ─────────────────────────────────────────────────────────────────────
    def submit_job(self, *, kind: str, value: str) -> Dict[str, Any]:
        """Queue a job. Returns {accepted, reason?, job_id?, job?}.

        Refuses if APEX is already running a job. The caller is responsible
        for surfacing the refusal to the user.
        """
        kind = (kind or "").strip().lower()
        value = (value or "").strip()
        if kind not in _VALID_KINDS:
            return {"accepted": False, "reason": f"unknown kind {kind!r}"}
        if not value:
            return {"accepted": False, "reason": "empty value"}

        # Budget guard — refuse new jobs if we're over the configured cap.
        try:
            from apex.quality.cost_tracker import BudgetExceeded, get_tracker
            get_tracker().check_budget()
        except BudgetExceeded as exc:
            return {"accepted": False, "reason": str(exc)}
        except Exception:
            pass

        with self._lock:
            if self._status != STATUS_IDLE:
                cur = self._current
                cur_summary = f"{cur.kind}:{cur.value}" if cur else "another job"
                return {
                    "accepted": False,
                    "reason": f"APEX is busy on {cur_summary} — wait or cancel",
                }
            job = Job(
                id=uuid.uuid4().hex[:10],
                kind=kind,
                value=value,
                submitted_at=_now_iso(),
            )
            self._status = STATUS_RUNNING
            self._current = job

        self._queue.put(job)
        self.log.info("Shell accepted job %s (%s=%s)", job.id, job.kind, _trim(job.value, 60))
        return {"accepted": True, "job_id": job.id, "job": job.to_dict()}

    # ─────────────────────────────────────────────────────────────────────
    # Inspection API
    # ─────────────────────────────────────────────────────────────────────
    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "status": self._status,
                "current_job": self._current.to_dict() if self._current else None,
                "history": [j.to_dict() for j in reversed(self._history)],
                "started": self._started,
            }

    def set_current_test_case(self, test_case: Any, *, source: str) -> None:
        """Called by the orchestrator after a TC is resolved. ``source`` is
        one of 'fixture' | 'tfs' | 'synthesis' so the dashboard can show
        where the steps came from.
        """
        try:
            payload = test_case.to_dict() if hasattr(test_case, "to_dict") else dict(test_case)
        except Exception:
            payload = {"id": getattr(test_case, "id", "?")}
        with self._lock:
            self._current_test_case = {**payload, "source": source}

    def get_current_test_case(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return dict(self._current_test_case) if self._current_test_case else None

    def set_current_script(self, *, class_name: str, file_name: str,
                           java_source: str, confidence: int = 0,
                           stage: str = "draft",
                           review_summary: Optional[Dict[str, Any]] = None) -> None:
        """Called as soon as Java is generated AND again after the panel
        refactor. ``stage`` ∈ {'draft', 'refactored', 'final'} so the
        dashboard can show 'APEX is drafting → refactored → finalised'.
        """
        with self._lock:
            self._current_script = {
                "class_name": class_name,
                "file_name": file_name,
                "java_source": java_source,
                "confidence": int(confidence),
                "stage": stage,
                "review_summary": dict(review_summary or {}),
                "ts": time.time(),
                "size_bytes": len(java_source.encode("utf-8")),
            }

    def get_current_script(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return dict(self._current_script) if self._current_script else None

    def record_step_result(self, step_number: int, *, passed: bool,
                           action: str = "", duration_ms: int = 0) -> None:
        """Mark a step's outcome on the current test case so the Steps panel
        can render it live (cyan pulse on running, green check on pass,
        red X on fail). Best-effort — never raises into the navigator."""
        with self._lock:
            if not self._current_test_case:
                return
            results = self._current_test_case.setdefault("step_results", {})
            results[str(step_number)] = {
                "passed": bool(passed),
                "action": action,
                "duration_ms": int(duration_ms),
                "ts": time.time(),
            }

    def get_log_snapshot(self, *, limit: int = 200) -> List[Dict[str, Any]]:
        with self._lock:
            entries = list(self._log_ring)[-limit:]
        return [e.to_dict() for e in entries]

    def register_listener(self) -> "queue.Queue[_LogRecord]":
        q: "queue.Queue[_LogRecord]" = queue.Queue(maxsize=500)
        with self._lock:
            self._listeners.append(q)
        return q

    def unregister_listener(self, q: "queue.Queue[_LogRecord]") -> None:
        with self._lock:
            try:
                self._listeners.remove(q)
            except ValueError:
                pass

    # ─────────────────────────────────────────────────────────────────────
    # Worker loop
    # ─────────────────────────────────────────────────────────────────────
    def _worker_loop(self) -> None:
        while True:
            job = self._queue.get()
            if job is None:
                if self._stop_flag.is_set():
                    self.log.info("Shell worker exiting")
                    return
                continue
            self._run_job(job)

    def _run_job(self, job: Job) -> None:
        job.status = "running"
        job.started_at = _now_iso()
        started_mono = time.monotonic()
        self.log.info("Shell starting job %s (%s)", job.id, job.kind)

        try:
            outcome = self._dispatch(job)
            job.verdict = outcome.get("verdict", "")
            job.artifacts = outcome.get("artifacts", {}) or {}
            job.status = "done" if outcome.get("ok") else "failed"
            if not outcome.get("ok") and outcome.get("error"):
                job.error = str(outcome["error"])
        except Exception as exc:  # noqa: BLE001
            job.status = "failed"
            job.error = f"{exc.__class__.__name__}: {exc}"
            self.log.exception("Shell job %s crashed", job.id)
        finally:
            job.finished_at = _now_iso()
            duration_ms = int((time.monotonic() - started_mono) * 1000)
            job.artifacts.setdefault("duration_ms", duration_ms)
            with self._lock:
                self._history.append(job)
                self._current = None
                self._status = STATUS_IDLE
            self.log.info("Shell job %s finished status=%s duration=%dms",
                          job.id, job.status, duration_ms)

    # ─────────────────────────────────────────────────────────────────────
    # Job dispatch
    # ─────────────────────────────────────────────────────────────────────
    def _dispatch(self, job: Job) -> Dict[str, Any]:
        if job.kind == JOB_KIND_TC:
            return self._run_tc(job.value)
        if job.kind == JOB_KIND_GOAL:
            return self._run_goal(job.value)
        if job.kind == JOB_KIND_DB:
            return self._run_db(job.value)
        return {"ok": False, "error": f"unsupported kind {job.kind!r}"}

    def _orchestrator_handle(self):
        # Build lazily so the tray boots fast.
        if self._orchestrator is not None:
            return self._orchestrator
        with self._orchestrator_lock:
            if self._orchestrator is None:
                self.log.info("Building ApexOrchestrator (first job — may take 10-20s)")
                from apex.orchestrator.apex_orchestrator import ApexOrchestrator
                self._orchestrator = ApexOrchestrator()
        return self._orchestrator

    def _run_tc(self, tc_id: str) -> Dict[str, Any]:
        orch = self._orchestrator_handle()
        result = orch.run_test_case(tc_id)
        return _summarise_run(result)

    def _run_goal(self, goal: str) -> Dict[str, Any]:
        orch = self._orchestrator_handle()
        result = orch.run_goal(goal)
        return _summarise_run(result)

    def _run_db(self, value: str) -> Dict[str, Any]:
        # value format: "template|payload" where payload is either
        # ``query:<query_name>`` or ``sql:<single SELECT statement>``
        if "|" not in value:
            return {"ok": False, "error": "db value must be 'template|query:NAME' or 'template|sql:SELECT ...'"}
        template, _, payload = value.partition("|")
        template = template.strip()
        payload = payload.strip()
        if not template or not payload:
            return {"ok": False, "error": "empty template or payload"}

        from apex.agents.db_agent import DBAgent
        from apex.codegen.db_config import DBConfig
        try:
            cfg = DBConfig.discover()
        except Exception as exc:
            return {"ok": False, "error": f"DBConfig load failed: {exc}"}
        agent = DBAgent(db_config=cfg, session_id=f"shell-{int(time.time())}")
        if not agent.available:
            return {"ok": False, "error": "no DB connections available"}

        if payload.lower().startswith("query:"):
            qr = agent.execute_named(template=template, query_name=payload[len("query:"):].strip())
        elif payload.lower().startswith("sql:"):
            qr = agent.execute(template=template, sql=payload[len("sql:"):].strip())
        else:
            return {"ok": False, "error": "payload must start with 'query:' or 'sql:'"}

        return {
            "ok": qr.passed,
            "verdict": f"{qr.engine} rows={qr.row_count} duration={qr.duration_ms}ms",
            "error": qr.error,
            "artifacts": {"db_result": qr.to_dict()},
        }

    # ─────────────────────────────────────────────────────────────────────
    # Log fan-out
    # ─────────────────────────────────────────────────────────────────────
    def _attach_log_handler(self) -> None:
        handler = _ShellLogHandler(self)
        # Attach to the root "APEX" logger so we catch everything the apex.utils
        # logger produces (handlers attached at child levels would miss other
        # modules logging through ``logging.getLogger`` directly).
        root = logging.getLogger()
        root.addHandler(handler)

    def _publish_log(self, entry: _LogRecord) -> None:
        with self._lock:
            self._log_ring.append(entry)
            dead: List["queue.Queue[_LogRecord]"] = []
            for q in self._listeners:
                try:
                    q.put_nowait(entry)
                except queue.Full:
                    # Listener too slow — drop them; SSE client will reconnect.
                    dead.append(q)
            for q in dead:
                try:
                    self._listeners.remove(q)
                except ValueError:
                    pass


# ────────────────────────────────────────────────────────────────────────
# Module-level singleton
# ────────────────────────────────────────────────────────────────────────
_INSTANCE: Optional[ShellRuntime] = None
_INSTANCE_LOCK = threading.Lock()


def get_runtime() -> ShellRuntime:
    global _INSTANCE
    if _INSTANCE is not None:
        return _INSTANCE
    with _INSTANCE_LOCK:
        if _INSTANCE is None:
            _INSTANCE = ShellRuntime()
    return _INSTANCE


# ────────────────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────────────────
def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _trim(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "..."


def _summarise_run(result: Any) -> Dict[str, Any]:
    """Convert an ApexRunResult-ish object into the shell's outcome dict."""
    ok = bool(getattr(result, "goal_achieved", False))
    verdict_parts: List[str] = []
    tc_id = getattr(result, "test_case_id", "") or getattr(result, "session_id", "")
    if tc_id:
        verdict_parts.append(f"id={tc_id}")
    passed = getattr(result, "passed_count", None)
    failed = getattr(result, "failed_count", None)
    if passed is not None and failed is not None:
        verdict_parts.append(f"steps {passed}/{passed + failed}")
    if hasattr(result, "bugs"):
        bugs = getattr(result, "bugs", []) or []
        if bugs:
            verdict_parts.append(f"bugs={len(bugs)}")
    artifacts: Dict[str, Any] = {}
    for attr in ("report_path", "pr_url", "session_id", "generated_script_path"):
        val = getattr(result, attr, None)
        if val:
            artifacts[attr] = str(val)
    return {
        "ok": ok,
        "verdict": " ".join(verdict_parts) or ("PASS" if ok else "FAIL"),
        "artifacts": artifacts,
    }
