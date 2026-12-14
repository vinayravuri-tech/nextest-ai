"""APEX shell — tray icon + local web UI that makes APEX feel always-on.

Single process. Three threads:

  * MAIN          — pystray icon loop (Windows requires the icon on the main thread)
  * SERVER thread — uvicorn / FastAPI on http://localhost:7777
  * WORKER thread — consumes the runtime's job queue and drives ApexOrchestrator

A single ``ShellRuntime`` singleton owns the orchestrator + job queue + status,
so every surface (tray menu, web UI, hotkey popup) talks to the same brain.
"""
from apex.shell.runtime import ShellRuntime, get_runtime

__all__ = ["ShellRuntime", "get_runtime"]
