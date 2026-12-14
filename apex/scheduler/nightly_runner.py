"""Nightly runner — APScheduler cron job that fires the orchestrator.

Reads ``APEX_NIGHTLY_CRON`` from config (default ``0 0 * * *`` — midnight).
Targets are configured via a small JSON file at ``fixtures/nightly.json``:

    {
        "test_cases": ["TC-1234", "TC-5678"],
        "suites":     [{"plan": 42, "suite": 1234}]
    }

If the file is absent or empty, the runner logs a warning and idles.
APScheduler is imported lazily so the module is importable in environments
without it; ``run_forever()`` raises a clear error if it can't construct
the scheduler.
"""
from __future__ import annotations

import json
import signal
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional

from apex.config import get_config
from apex.orchestrator.apex_orchestrator import ApexOrchestrator
from apex.utils.logger import get_logger


class NightlyRunner:
    """Wraps APScheduler with APEX-specific job assembly."""

    def __init__(self, *, orchestrator: Optional[ApexOrchestrator] = None) -> None:
        self.cfg = get_config()
        self.log = get_logger("SCHEDULER")
        self.orchestrator = orchestrator
        self._stop = threading.Event()

    # ─────────────────────────────────────────────────────────────────────
    def run_forever(self) -> None:
        try:
            from apscheduler.schedulers.blocking import BlockingScheduler  # type: ignore
            from apscheduler.triggers.cron import CronTrigger  # type: ignore
        except Exception as exc:
            raise RuntimeError(f"apscheduler is not installed: {exc}") from exc

        targets = self._load_targets()
        if not targets["test_cases"] and not targets["suites"]:
            self.log.warning(
                "No nightly targets configured. Drop a JSON file at %s with keys "
                '`test_cases` and/or `suites` and APEX will run them on schedule.',
                self._targets_path(),
            )

        scheduler = BlockingScheduler()
        trigger = CronTrigger.from_crontab(self.cfg.nightly_cron)
        scheduler.add_job(self._run_targets, trigger=trigger, id="apex-nightly")
        self.log.info("Nightly scheduler armed: cron=%s, targets=%s", self.cfg.nightly_cron, targets)

        # Allow Ctrl-C to shut down cleanly on Windows + POSIX.
        def _handle(_signum, _frame):
            self.log.info("Shutdown signal received — stopping scheduler...")
            scheduler.shutdown(wait=False)
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, _handle)
            except (AttributeError, ValueError):
                pass

        try:
            scheduler.start()
        except (KeyboardInterrupt, SystemExit):
            pass

    def run_once_now(self) -> None:
        """Convenience for testing the runner without waiting for the cron tick."""
        self._run_targets()

    # ─────────────────────────────────────────────────────────────────────
    def _run_targets(self) -> None:
        targets = self._load_targets()
        orchestrator = self.orchestrator or ApexOrchestrator()
        start = time.monotonic()

        run_count = 0
        for tc_id in targets["test_cases"]:
            try:
                orchestrator.run_test_case(tc_id)
                run_count += 1
            except Exception as exc:
                self.log.error("Nightly run for %s failed: %s", tc_id, exc)

        for suite in targets["suites"]:
            plan_id = suite.get("plan")
            suite_id = suite.get("suite")
            if not (plan_id and suite_id):
                continue
            try:
                cases = orchestrator.integrator.fetch_suite(plan_id=plan_id, suite_id=suite_id)
            except Exception as exc:
                self.log.error("Nightly suite fetch failed (plan=%s suite=%s): %s", plan_id, suite_id, exc)
                continue
            for tc in cases:
                try:
                    orchestrator.run_test_case(tc.id)
                    run_count += 1
                except Exception as exc:
                    self.log.error("Nightly run for %s failed: %s", tc.id, exc)

        elapsed = int(time.monotonic() - start)
        self.log.info("Nightly run complete: %d run(s) in %ds", run_count, elapsed)

    # ─────────────────────────────────────────────────────────────────────
    def _targets_path(self) -> Path:
        return Path(self.cfg.fixtures_dir) / "nightly.json"

    def _load_targets(self) -> Dict[str, List]:
        path = self._targets_path()
        if not path.exists():
            return {"test_cases": [], "suites": []}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            self.log.error("Could not parse %s: %s", path, exc)
            return {"test_cases": [], "suites": []}
        return {
            "test_cases": list(data.get("test_cases") or []),
            "suites": list(data.get("suites") or []),
        }
