"""APEX local web shell — FastAPI at http://localhost:7777.

Endpoints:

  GET  /                      → the chat UI (single-page HTML, no build step)
  GET  /api/status            → {status, current_job, history}
  POST /api/run               → {kind, value}; returns {accepted, job_id|reason}
  GET  /api/logs?limit=200    → recent log entries (one-shot snapshot)
  GET  /api/logs/stream       → Server-Sent Events stream of live logs
  GET  /api/db/templates      → list of discovered JdbcTemplate beans
  POST /api/shutdown          → terminate the shell (asks the runtime to stop)

Design notes
------------
* All long-running work goes through ``ShellRuntime.submit_job`` — handlers
  never call the orchestrator directly. That keeps the server thread
  responsive even when APEX is mid-run.
* SSE (Server-Sent Events) is used for the log stream instead of WebSockets
  because it's strictly one-way (server→client) and works through any HTTP
  proxy without special handling. ``EventSource`` is built into browsers.
* The HTML is loaded from a sibling ``templates/index.html`` file so it can
  be edited without restarting the server (Uvicorn's auto-reload is off in
  the shell because it would tear down the runtime singleton).
"""
from __future__ import annotations

import asyncio
import json
import queue
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from apex.shell.runtime import get_runtime
from apex.utils.logger import get_logger


_TEMPLATES_DIR = Path(__file__).parent / "templates"
_INDEX_HTML = _TEMPLATES_DIR / "index.html"


class RunRequest(BaseModel):
    kind: str = Field(..., description="tc | goal | db")
    value: str = Field(..., description="payload — TC id, goal text, or 'template|query:NAME'")


class DeliverRequest(BaseModel):
    file_path: Optional[str] = Field(None, description="Java file to deliver; default = latest in output/generated/")
    feature: Optional[str] = Field(None, description="Override apex/<feature>/ subdir")
    open_ide: bool = Field(True, description="Launch IntelliJ on the new file")
    dry_run: bool = Field(False, description="Don't write — just describe what would happen")


def create_app() -> FastAPI:
    """Build the FastAPI app. The runtime singleton is shared with the tray."""
    app = FastAPI(title="APEX Shell", version="1.0")
    runtime = get_runtime()
    log = get_logger("SHELL-WEB")

    @app.get("/", response_class=HTMLResponse)
    async def index() -> HTMLResponse:
        if not _INDEX_HTML.exists():
            return HTMLResponse("<h1>APEX</h1><p>UI template missing.</p>", status_code=500)
        return HTMLResponse(_INDEX_HTML.read_text(encoding="utf-8"))

    @app.get("/api/status")
    async def status() -> JSONResponse:
        return JSONResponse(runtime.get_status())

    @app.post("/api/run")
    async def run(req: RunRequest) -> JSONResponse:
        result = runtime.submit_job(kind=req.kind, value=req.value)
        code = 200 if result.get("accepted") else 409
        return JSONResponse(result, status_code=code)

    @app.get("/api/logs")
    async def logs(limit: int = 200) -> JSONResponse:
        limit = max(1, min(int(limit), 600))
        return JSONResponse({"logs": runtime.get_log_snapshot(limit=limit)})

    @app.get("/api/logs/stream")
    async def logs_stream(request: Request) -> StreamingResponse:
        listener = runtime.register_listener()

        async def event_source() -> Any:
            # Send the recent snapshot first so a new connection sees context.
            for entry in runtime.get_log_snapshot(limit=80):
                yield _sse(entry)
            try:
                while True:
                    if await request.is_disconnected():
                        break
                    # Block briefly in an executor so we don't hog the loop.
                    entry = await asyncio.get_event_loop().run_in_executor(
                        None, _drain_one, listener,
                    )
                    if entry is None:
                        # heartbeat — keeps the connection alive through proxies
                        yield ": keepalive\n\n"
                        continue
                    yield _sse(entry.to_dict())
            finally:
                runtime.unregister_listener(listener)

        return StreamingResponse(event_source(), media_type="text/event-stream")

    @app.get("/api/db/templates")
    async def db_templates() -> JSONResponse:
        try:
            from apex.codegen.db_config import DBConfig
            cfg = DBConfig.discover()
            templates = [
                {"name": c.bean_id, "engine": c.engine,
                 "data_source": c.data_source_bean, "url": _redact_for_display(c.url)}
                for c in cfg.connections.values()
            ]
            queries = sorted(cfg.queries.keys())
            return JSONResponse({"templates": templates, "queries": queries[:500]})
        except Exception as exc:
            return JSONResponse({"templates": [], "queries": [], "error": str(exc)})

    @app.get("/api/script/current")
    async def current_script() -> JSONResponse:
        """Java that's currently being written / refactored. Powers the
        dashboard's Live Script panel. Returns null until the CoderAgent
        finishes the first draft on the current run."""
        try:
            from apex.shell.runtime import get_runtime
            return JSONResponse({"script": get_runtime().get_current_script()})
        except Exception as exc:
            return JSONResponse({"script": None, "error": str(exc)})

    @app.get("/api/test-case/current")
    async def current_test_case() -> JSONResponse:
        """The TC currently loaded for the running job + where the steps
        came from (fixture / TFS / synthesis) + per-step execution status.
        Powers the dashboard's Test Case Steps panel."""
        try:
            from apex.shell.runtime import get_runtime
            tc = get_runtime().get_current_test_case()
        except Exception as exc:
            return JSONResponse({"test_case": None, "error": str(exc)})
        return JSONResponse({"test_case": tc})

    @app.get("/api/voice/status")
    async def voice_status() -> JSONResponse:
        """Wake-loop on/off + mic availability."""
        try:
            from apex.voice.voice_shell import get_voice_shell
            shell = get_voice_shell()
            try:
                from apex.voice.voice_input import VoiceInput
                available = VoiceInput().available
            except Exception:
                available = False
            return JSONResponse({
                "available": available,
                "wake_active": shell.wake_loop_active,
            })
        except Exception as exc:
            return JSONResponse({"available": False, "wake_active": False, "error": str(exc)})

    @app.post("/api/voice")
    async def voice_cmd(payload: Dict[str, Any]) -> JSONResponse:
        """Trigger a voice action without using the mic.

        Body: {"action": "push_to_talk"|"wake_start"|"wake_stop"|"dispatch", "text"?: str}
        Push-to-talk runs on a background thread and returns immediately.
        Dispatch synchronously routes ``text`` through the intent classifier.
        """
        action = str(payload.get("action") or "").lower()
        try:
            from apex.voice.voice_shell import get_voice_shell
            shell = get_voice_shell()
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=500)

        if action == "push_to_talk":
            import threading
            threading.Thread(target=shell.push_to_talk, daemon=True).start()
            return JSONResponse({"ok": True, "started": True})
        if action == "wake_start":
            ok = shell.start_wake_loop()
            return JSONResponse({"ok": ok, "wake_active": shell.wake_loop_active})
        if action == "wake_stop":
            shell.stop_wake_loop()
            return JSONResponse({"ok": True, "wake_active": False})
        if action == "dispatch":
            text = str(payload.get("text") or "")
            if not text:
                return JSONResponse({"ok": False, "error": "missing text"}, status_code=400)
            outcome = shell.dispatch(text)
            return JSONResponse({"ok": True, **outcome.to_dict()})
        return JSONResponse({"ok": False, "error": f"unknown action {action!r}"}, status_code=400)

    @app.get("/api/capability")
    async def capability() -> JSONResponse:
        """Capability manifest for the dashboard's boot beacon."""
        try:
            from apex.observability import capability_manifest
            return JSONResponse(capability_manifest())
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=500)

    @app.get("/api/trace")
    async def trace(n: int = 60, agent: Optional[str] = None,
                    session_id: Optional[str] = None) -> JSONResponse:
        """Decision Trace events — the dashboard's flight-recorder timeline."""
        from apex.observability import recent
        n = max(1, min(int(n), 500))
        return JSONResponse({"events": recent(n=n, agent=agent, session_id=session_id)})

    @app.get("/api/crew")
    async def crew() -> JSONResponse:
        """Senior-crew brief + retro from the latest run JSON.

        Returns ``{briefing, retrospective, review_panel, run_id}`` —
        the dashboard's Crew panel polls this.
        """
        from pathlib import Path
        import json
        from apex.config import get_config
        cfg = get_config()
        reports_dir = Path(cfg.reports_dir)
        if not reports_dir.exists():
            return JSONResponse({"briefing": {}, "retrospective": {}, "review_panel": {}})
        candidates = sorted(
            reports_dir.glob("*.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if not candidates:
            return JSONResponse({"briefing": {}, "retrospective": {}, "review_panel": {}})
        try:
            data = json.loads(candidates[0].read_text(encoding="utf-8"))
        except Exception as exc:
            return JSONResponse({"error": str(exc), "briefing": {}, "retrospective": {}, "review_panel": {}})
        return JSONResponse({
            "run_id": data.get("session_id", ""),
            "test_case": (data.get("test_case") or {}).get("id", ""),
            "briefing": data.get("briefing") or {},
            "retrospective": data.get("retrospective") or {},
            "functional_outcome": data.get("functional_outcome") or {},
            "scenario_intent": data.get("scenario_intent") or {},
            "review_panel": data.get("review_panel") or {},
            "generated_at": candidates[0].stat().st_mtime,
        })

    @app.post("/api/converse")
    async def converse(payload: Dict[str, Any]) -> JSONResponse:
        """Send one utterance into the multi-turn conversational agent.

        Body: {"text": "..."}
        Returns the agent's reply (action + speak + follow_up) plus the
        current conversation history snapshot so the UI can render it.
        """
        text = str(payload.get("text") or "").strip()
        if not text:
            return JSONResponse({"ok": False, "error": "missing text"}, status_code=400)
        try:
            from apex.voice.voice_shell import get_voice_shell
            from apex.voice.conversation import get_conversation
            shell = get_voice_shell()
            outcome = shell.converse(text)
            conv = get_conversation().snapshot()
            return JSONResponse({"ok": True, **outcome.to_dict(), "conversation": conv})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=500)

    @app.get("/api/converse/state")
    async def converse_state() -> JSONResponse:
        """Read the conversation history + pending slot for the UI."""
        try:
            from apex.voice.conversation import get_conversation
            return JSONResponse({"ok": True, "conversation": get_conversation().snapshot()})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)})

    @app.post("/api/converse/reset")
    async def converse_reset() -> JSONResponse:
        try:
            from apex.voice.conversation import get_conversation
            get_conversation().end_session()
            return JSONResponse({"ok": True})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=500)

    @app.get("/api/stream/screenshot")
    async def stream_screenshot(max_age_s: float = 60.0) -> Any:
        """Latest screenshot APEX has captured. Powers the live browser-stream panel.

        Returns the newest PNG modified within ``max_age_s`` seconds. If
        nothing recent exists we return 204 so the client can show an
        "idle — no live run" placeholder instead of a stale frame.
        """
        from pathlib import Path
        import time
        from fastapi.responses import FileResponse, Response
        from apex.config import get_config
        cfg = get_config()
        root = Path(cfg.screenshots_dir)
        if not root.exists():
            return Response(status_code=204)
        newest: Optional[Path] = None
        newest_mtime = 0.0
        now = time.time()
        for p in root.rglob("*.png"):
            try:
                m = p.stat().st_mtime
            except OSError:
                continue
            if m > newest_mtime:
                newest = p
                newest_mtime = m
        if newest is None or (now - newest_mtime) > max_age_s:
            return Response(status_code=204)
        # Disable browser caching so successive frames actually update.
        return FileResponse(
            newest,
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate",
                "X-APEX-Screenshot-Age": f"{int(now - newest_mtime)}",
                "X-APEX-Screenshot-Name": newest.name,
            },
        )

    @app.get("/api/artifacts")
    async def artifacts() -> JSONResponse:
        """List the most recent artifacts on disk — the answer to "where is the work?"."""
        from pathlib import Path
        from apex.config import get_config
        cfg = get_config()

        def _latest(directory: Path, *, glob: str, limit: int = 5) -> list:
            if not directory.exists():
                return []
            items = [p for p in directory.glob(glob) if p.is_file()]
            items.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            return [
                {
                    "name": p.name,
                    "path": str(p),
                    "size": p.stat().st_size,
                    "modified": p.stat().st_mtime,
                    "url": f"/api/artifacts/file?path={p}",
                }
                for p in items[:limit]
            ]

        return JSONResponse({
            "reports":       _latest(Path(cfg.reports_dir), glob="*.html"),
            "report_json":   _latest(Path(cfg.reports_dir), glob="*.json"),
            "screenshots":   _latest(Path(cfg.screenshots_dir), glob="**/*.png", limit=8),
            "videos":        _latest(Path(cfg.videos_dir), glob="*.mp4"),
            "generated":     _latest(Path(cfg.generated_dir), glob="*.java"),
            "delivered": _latest(
                Path(cfg.local_repo_path) / "src/test/java/com/example/app/scripts/apex"
                if cfg.has_local_repo else Path("."),
                glob="**/*.java", limit=8,
            ) if cfg.has_local_repo else [],
            "db_audit":      _latest(Path(cfg.reports_dir).parent / "db-audit", glob="*.jsonl"),
        })

    @app.get("/api/artifacts/file")
    async def artifact_file(path: str) -> Any:
        """Serve a single artifact file inline. Restricted to APEX's output dirs."""
        from pathlib import Path
        from fastapi.responses import FileResponse
        from apex.config import get_config
        cfg = get_config()
        target = Path(path).resolve()
        # Only allow paths under APEX's output dirs or the team repo's apex subtree.
        allowed_roots = [
            Path(cfg.reports_dir).resolve(),
            Path(cfg.screenshots_dir).resolve(),
            Path(cfg.videos_dir).resolve(),
            Path(cfg.generated_dir).resolve(),
            (Path(cfg.reports_dir).parent / "db-audit").resolve(),
        ]
        if cfg.has_local_repo:
            allowed_roots.append((Path(cfg.local_repo_path) / "src/test/java/com/example/app/scripts/apex").resolve())
        if not any(str(target).startswith(str(r)) for r in allowed_roots):
            return JSONResponse({"error": "path not allowed"}, status_code=403)
        if not target.exists():
            return JSONResponse({"error": "not found"}, status_code=404)
        return FileResponse(target)

    @app.get("/api/cost")
    async def cost() -> JSONResponse:
        from apex.quality.cost_tracker import get_tracker
        snap = get_tracker().snapshot()
        recent = get_tracker().recent(n=10)
        payload = snap.to_dict()
        payload["recent"] = recent
        return JSONResponse(payload)

    @app.post("/api/deliver")
    async def deliver(req: DeliverRequest) -> JSONResponse:
        """Place the latest (or specified) generated Java in the team repo + open IDE."""
        try:
            from apex.config import get_config
            from apex.integration.code_deliverer import CodeDeliverer, find_latest_generated
            cfg = get_config()
            deliverer = CodeDeliverer()
            if not deliverer.available:
                return JSONResponse(
                    {"delivered": False, "error": "APEX_LOCAL_REPO_PATH not configured"},
                    status_code=400,
                )
            if req.file_path:
                from pathlib import Path
                target = Path(req.file_path)
            else:
                from pathlib import Path
                target = find_latest_generated(Path(cfg.generated_dir))
                if target is None:
                    return JSONResponse(
                        {"delivered": False, "error": "no generated .java files found"},
                        status_code=404,
                    )
            result = deliverer.deliver_file(
                target, feature=req.feature, open_ide=req.open_ide, dry_run=req.dry_run,
            )
            payload = result.to_dict()
            ok = result.delivered or req.dry_run
            return JSONResponse(payload, status_code=200 if ok else 500)
        except Exception as exc:
            return JSONResponse({"delivered": False, "error": str(exc)}, status_code=500)

    @app.post("/api/shutdown")
    async def shutdown() -> JSONResponse:
        runtime.stop()
        # Schedule a forced exit so uvicorn returns from serve().
        import os, threading
        threading.Timer(0.5, lambda: os._exit(0)).start()
        return JSONResponse({"ok": True})

    log.debug("APEX shell FastAPI app constructed")
    return app


def _drain_one(listener: "queue.Queue") -> Optional[Any]:
    try:
        return listener.get(timeout=15.0)
    except queue.Empty:
        return None


def _sse(payload: Dict[str, Any]) -> str:
    return f"data: {json.dumps(payload)}\n\n"


def _redact_for_display(url: str) -> str:
    """Strip embedded creds for display purposes only."""
    if not url:
        return ""
    import re
    return re.sub(r"(://)([^@/]+)@", r"\1***@", url)
