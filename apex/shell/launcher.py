"""APEX shell launcher — boots the runtime, web server, and tray icon.

Called from ``apex shell`` (see ``apex/main.py``). Splits into:

  1. Pre-warm the singleton runtime so the log handler is attached BEFORE
     uvicorn starts (otherwise uvicorn's first log lines are lost).
  2. Start uvicorn in a background thread, bound to 127.0.0.1:7777.
  3. Hand the main thread to ``run_tray`` (pystray + Tk popups require it).

Stopping
--------
Quit from the tray → ``run_tray`` calls ``os._exit(0)``. That's blunt but
correct: uvicorn + the orchestrator both spin threads that don't unwind
cleanly on shutdown, and forcing exit avoids a 10s hang while threads
are joined. The runtime's job queue is in-memory; nothing persists past
process death by design.
"""
from __future__ import annotations

import socket
import threading
from typing import Optional

from apex.shell.runtime import get_runtime
from apex.shell.tray import WEB_URL, run_tray
from apex.shell.web_server import create_app
from apex.utils.logger import get_logger


DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 7777


def launch(*, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
           open_browser: bool = True, no_tray: bool = False) -> int:
    """Boot the shell. Returns the process exit code."""
    log = get_logger("SHELL-LAUNCH")

    # Pre-warm runtime so the log handler is attached early.
    runtime = get_runtime()
    runtime.start()

    # APEX_DEMO_WARMUP=true → eagerly construct the orchestrator + caches
    # at shell boot so the first user job on stage doesn't pay 10-20s of
    # lazy initialisation. Default is off; opt in only for demos.
    import os as _os
    if _os.getenv("APEX_DEMO_WARMUP", "").lower() in {"1", "true", "yes"}:
        try:
            log.info("APEX_DEMO_WARMUP=true — pre-building orchestrator + caches...")
            from apex.quality.demo_ready import run as _demo_ready_run
            _ = _demo_ready_run()
            log.info("Warmup complete; first user job will be instant")
        except Exception as exc:
            log.warning("Demo warmup failed (non-fatal): %s", exc)

    if _port_in_use(host, port):
        log.warning("Port %s:%d is already in use — assuming APEX shell is running there.",
                    host, port)
        import webbrowser
        webbrowser.open(f"http://{host}:{port}")
        return 0

    # Start uvicorn in a background thread.
    server_thread = threading.Thread(
        target=_run_uvicorn,
        kwargs={"host": host, "port": port},
        name="apex-shell-uvicorn",
        daemon=True,
    )
    server_thread.start()
    log.info("APEX shell web UI: http://%s:%d", host, port)

    if no_tray:
        # Headless mode — keep the main thread alive on a join.
        log.info("Running shell in headless mode (no tray). Ctrl+C to stop.")
        try:
            server_thread.join()
        except KeyboardInterrupt:
            log.info("Interrupted; exiting")
        return 0

    # Tray runs on the main thread; it blocks until the user clicks Quit.
    try:
        run_tray(web_url=f"http://{host}:{port}", open_browser=open_browser)
    except KeyboardInterrupt:
        log.info("Interrupted from terminal; exiting")
    return 0


def _run_uvicorn(*, host: str, port: int) -> None:
    """Boot uvicorn. Imported lazily so a missing fastapi/uvicorn doesn't crash CLI -h."""
    try:
        import uvicorn
    except ImportError:
        get_logger("SHELL-LAUNCH").error(
            "uvicorn missing. Install with: pip install fastapi uvicorn pystray pillow keyboard"
        )
        return
    app = create_app()
    # log_level="warning" — we already have rich logs at INFO via the
    # apex root logger; uvicorn's per-request lines would just duplicate
    # in the live-log pane.
    uvicorn.run(app, host=host, port=port, log_level="warning",
                access_log=False, lifespan="off")


def _port_in_use(host: str, port: int) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.4)
            return s.connect_ex((host, port)) == 0
    except OSError:
        return False
