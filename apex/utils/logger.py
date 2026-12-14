"""APEX structured logging.

Two surfaces:
- A Rich-powered console for interactive runs (colour, alignment, panels).
- A plain file logger for archival of everything an agent emitted.

Every agent gets a logger named ``APEX-<COMPONENT>``. The console formatter
right-aligns the component to a fixed width so the log lines line up.
"""
from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.logging import RichHandler

_CONSOLE: Optional[Console] = None
_CONFIGURED = False


def _force_utf8_stdio() -> None:
    """Best-effort: switch stdio to UTF-8 with replacement for un-encodable chars.

    On Windows, Python 3.7+ exposes ``reconfigure``. If it isn't available
    (e.g. wrapped streams) we silently skip; downstream handlers below also
    set Rich's modern-Windows-API path to bypass the cp1252 console codec.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass


def _console() -> Console:
    global _CONSOLE
    if _CONSOLE is None:
        _force_utf8_stdio()
        _CONSOLE = Console(
            highlight=False,
            # Force Rich onto the modern Windows console API path. The legacy
            # path uses Win32 writes that respect the active code page, which
            # is cp1252 on most en-US Windows installs and rejects e.g. emoji.
            legacy_windows=False,
        )
    return _CONSOLE


def get_console() -> Console:
    """Return the shared Rich console (one per process)."""
    return _console()


def configure_logging(log_dir: Optional[Path] = None, level: int = logging.INFO) -> None:
    """Wire up the root logger. Idempotent — safe to call multiple times."""
    global _CONFIGURED
    if _CONFIGURED:
        return

    root = logging.getLogger()
    root.setLevel(level)
    # Clear any pre-existing handlers (e.g. if a library configured logging first).
    root.handlers.clear()

    rich_handler = RichHandler(
        console=_console(),
        show_time=True,
        show_path=False,
        markup=False,
        rich_tracebacks=True,
        omit_repeated_times=False,
        log_time_format="[%H:%M:%S]",
    )
    rich_handler.setLevel(level)
    rich_handler.setFormatter(logging.Formatter("%(name)-22s | %(message)s"))
    root.addHandler(rich_handler)

    if log_dir is not None:
        log_dir = Path(log_dir)
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_dir / "apex.log",
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)-7s %(name)-24s %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
        root.addHandler(file_handler)

    # Quiet a few overly chatty third-party loggers.
    for noisy in ("urllib3", "selenium.webdriver.remote", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    _CONFIGURED = True


def get_logger(component: str) -> logging.Logger:
    """Return a logger named ``APEX-<COMPONENT>``.

    Does NOT trigger lazy configuration. Reason: many modules grab their
    logger at import time (``_log = get_logger("BROWSER")``). If get_logger
    auto-configured, the FIRST import-time call would lock in handlers with
    no log_dir, and main()'s later ``configure_logging(log_dir=...)`` would
    no-op (due to the _CONFIGURED guard) — the file handler would never
    attach. By the standard Python-logging contract, getLogger() is cheap
    and configuration is a separate explicit step. Callers ensure
    ``configure_logging()`` runs once before any output is emitted.
    """
    return logging.getLogger(f"APEX-{component.upper()}")


def emergency_print(message: str) -> None:
    """Last-resort print when logging itself has failed."""
    sys.stderr.write(f"[APEX-EMERGENCY] {message}\n")
    sys.stderr.flush()
