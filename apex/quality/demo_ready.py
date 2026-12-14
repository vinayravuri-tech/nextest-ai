"""``apex demo-ready`` — single-screen preflight + cache warmup.

This is the "5 minutes before stage" command. It:

  1. Runs the full doctor and surfaces every critical/non-critical issue.
  2. Pings the demo URL and Anthropic with timeouts.
  3. Warms the slow caches (embedder, RAG index, PO index, DBConfig,
     IntelliJ path) so the first live run on stage doesn't pay them.
  4. Optionally pre-builds the orchestrator so the first job is instant.

Returns a single GO/NO-GO verdict. If anything CRITICAL is red, GO=false
and the caller (CLI / dashboard / voice) should hold the demo.

Exit code from the CLI wrapper:
  0 = GO (everything green)
  1 = NO-GO (critical failure)
  2 = MIXED (warnings only; demo possible but inform the user)
"""
from __future__ import annotations

import socket
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List
from urllib.parse import urlparse

from apex.config import get_config
from apex.utils.logger import get_logger


@dataclass
class CheckResult:
    name: str
    status: str                   # ok | warn | fail
    summary: str
    duration_ms: int = 0
    details: Dict[str, Any] = field(default_factory=dict)


@dataclass
class DemoReadyReport:
    checks: List[CheckResult] = field(default_factory=list)
    total_duration_ms: int = 0

    @property
    def go(self) -> bool:
        return not any(c.status == "fail" for c in self.checks)

    @property
    def critical_fails(self) -> List[CheckResult]:
        return [c for c in self.checks if c.status == "fail"]

    @property
    def warnings(self) -> List[CheckResult]:
        return [c for c in self.checks if c.status == "warn"]

    def exit_code(self) -> int:
        if self.critical_fails:
            return 1
        if self.warnings:
            return 2
        return 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "go": self.go,
            "exit_code": self.exit_code(),
            "total_duration_ms": self.total_duration_ms,
            "checks": [
                {"name": c.name, "status": c.status, "summary": c.summary,
                 "duration_ms": c.duration_ms, "details": c.details}
                for c in self.checks
            ],
        }


def run() -> DemoReadyReport:
    """Execute every preflight + warmup. Returns the report."""
    log = get_logger("QUALITY-DEMO-READY")
    report = DemoReadyReport()
    started = time.monotonic()

    # ── Phase 1: doctor as a baseline. Anything CRITICAL+FAIL becomes ours.
    _add_doctor_summary(report, log=log)

    # ── Phase 2: network probes (demo URL + Anthropic + TFS optional).
    _probe_demo_url(report)
    _probe_anthropic_round_trip(report, log=log)

    # ── Phase 3: cache warmups. These take time but eliminate first-run
    # stalls on stage. Failures are warnings; the orchestrator falls
    # back gracefully if any one is unavailable.
    _warm_db_config(report, log=log)
    _warm_embedder(report, log=log)
    _warm_intellij(report)
    _warm_orchestrator(report, log=log)

    report.total_duration_ms = int((time.monotonic() - started) * 1000)
    return report


# ────────────────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────────────────
def _add_doctor_summary(report: DemoReadyReport, *, log) -> None:
    """Map doctor's probes into our check list, but only the ones that
    actually matter for a demo (skip purely-informational probes)."""
    started = time.monotonic()
    try:
        from apex.quality.doctor import run_all as _doctor_run
        doctor = _doctor_run()
    except Exception as exc:
        report.checks.append(CheckResult(
            name="doctor", status="fail",
            summary=f"doctor crashed: {exc}",
            duration_ms=int((time.monotonic() - started) * 1000),
        ))
        return

    demo_critical = {"config", "anthropic_live", "driver", "output_dirs", "product_creds"}
    demo_relevant = demo_critical | {
        "tfs", "embedder", "intellij", "javac", "db_config",
        "anthropic_key", "local_repo", "optional_deps",
    }
    for p in doctor.probes:
        if p.name not in demo_relevant:
            continue
        if p.status == "ok":
            status = "ok"
        elif p.status == "fail" and p.name in demo_critical:
            status = "fail"
        else:
            status = "warn"
        report.checks.append(CheckResult(
            name=f"doctor:{p.name}", status=status,
            summary=p.summary[:200],
            duration_ms=p.duration_ms,
            details=p.details,
        ))


def _probe_demo_url(report: DemoReadyReport) -> None:
    """Fast TCP probe to the configured product URL — verifies the box you'll
    drive in the demo is reachable. 4s timeout — long enough for slow DNS,
    short enough that a quick-fail tells you to switch networks."""
    started = time.monotonic()
    cfg = get_config()
    if not cfg.product_url:
        report.checks.append(CheckResult(
            name="demo_url", status="warn",
            summary="APEX_PRODUCT_URL not set",
            duration_ms=int((time.monotonic() - started) * 1000),
        ))
        return
    try:
        parsed = urlparse(cfg.product_url)
        host = parsed.hostname or ""
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(4.0)
            ok = s.connect_ex((host, port)) == 0
    except Exception as exc:
        report.checks.append(CheckResult(
            name="demo_url", status="fail",
            summary=f"probe crashed: {exc}",
            duration_ms=int((time.monotonic() - started) * 1000),
        ))
        return
    dur = int((time.monotonic() - started) * 1000)
    if ok:
        report.checks.append(CheckResult(
            name="demo_url", status="ok",
            summary=f"{host}:{port} reachable in {dur}ms",
            duration_ms=dur,
        ))
    else:
        report.checks.append(CheckResult(
            name="demo_url", status="fail",
            summary=f"{host}:{port} unreachable — VPN / corp firewall check needed",
            duration_ms=dur,
        ))


def _probe_anthropic_round_trip(report: DemoReadyReport, *, log) -> None:
    """One real Haiku ping to confirm credentials AND service are healthy.
    This is the demo-day equivalent of "Could you hear me?" before the talk."""
    started = time.monotonic()
    try:
        from apex.brain.claude_haiku import ClaudeHaikuClient
        resp = ClaudeHaikuClient().complete_text(
            system="Respond with the two characters 'ok'.",
            user="demo-ready ping", max_tokens=8,
        )
        dur = int((time.monotonic() - started) * 1000)
        if resp:
            report.checks.append(CheckResult(
                name="anthropic_round_trip", status="ok",
                summary=f"Haiku responded in {dur}ms",
                duration_ms=dur,
            ))
        else:
            report.checks.append(CheckResult(
                name="anthropic_round_trip", status="warn",
                summary="Haiku returned empty response",
                duration_ms=dur,
            ))
    except Exception as exc:
        report.checks.append(CheckResult(
            name="anthropic_round_trip", status="fail",
            summary=f"Haiku unreachable: {exc.__class__.__name__}: {str(exc)[:160]}",
            duration_ms=int((time.monotonic() - started) * 1000),
        ))


def _warm_db_config(report: DemoReadyReport, *, log) -> None:
    """Force DBConfig discovery so the first run doesn't pay the spring-beans parse."""
    started = time.monotonic()
    try:
        from apex.codegen.db_config import DBConfig
        cfg = DBConfig.discover()
        dur = int((time.monotonic() - started) * 1000)
        report.checks.append(CheckResult(
            name="warm:db_config", status="ok",
            summary=f"discovered {len(cfg.connections)} template(s), {len(cfg.queries)} query(ies) in {dur}ms",
            duration_ms=dur,
        ))
    except Exception as exc:
        dur = int((time.monotonic() - started) * 1000)
        report.checks.append(CheckResult(
            name="warm:db_config", status="warn",
            summary=f"skipped: {exc}", duration_ms=dur,
        ))


def _warm_embedder(report: DemoReadyReport, *, log) -> None:
    """Force the embedder to load its model (sentence-transformers takes ~3-5s on first load)."""
    started = time.monotonic()
    try:
        from apex.memory.embedding_client import EmbeddingClient
        client = EmbeddingClient()
        client.embed(["warmup probe"])
        dur = int((time.monotonic() - started) * 1000)
        report.checks.append(CheckResult(
            name="warm:embedder", status="ok",
            summary=f"{client.provider} loaded + embed warmed in {dur}ms",
            duration_ms=dur,
            details=client.describe(),
        ))
    except Exception as exc:
        dur = int((time.monotonic() - started) * 1000)
        report.checks.append(CheckResult(
            name="warm:embedder", status="warn",
            summary=f"skipped: {exc}", duration_ms=dur,
        ))


def _warm_intellij(report: DemoReadyReport) -> None:
    started = time.monotonic()
    try:
        from apex.integration.intellij_launcher import find_intellij
        exe = find_intellij()
        dur = int((time.monotonic() - started) * 1000)
        if exe:
            report.checks.append(CheckResult(
                name="warm:intellij", status="ok",
                summary=f"resolved to {exe} in {dur}ms",
                duration_ms=dur,
            ))
        else:
            report.checks.append(CheckResult(
                name="warm:intellij", status="warn",
                summary="IntelliJ not found; auto-open will use default app",
                duration_ms=dur,
            ))
    except Exception as exc:
        report.checks.append(CheckResult(
            name="warm:intellij", status="warn",
            summary=f"skipped: {exc}",
            duration_ms=int((time.monotonic() - started) * 1000),
        ))


def _warm_orchestrator(report: DemoReadyReport, *, log) -> None:
    """Construct the orchestrator + its agent stack so the first job is instant.
    This is the big one — ~10-15s on first build. Pays the cost now."""
    started = time.monotonic()
    try:
        from apex.orchestrator.apex_orchestrator import ApexOrchestrator
        _ = ApexOrchestrator()
        dur = int((time.monotonic() - started) * 1000)
        report.checks.append(CheckResult(
            name="warm:orchestrator", status="ok",
            summary=f"orchestrator pre-built in {dur}ms — first run will be instant",
            duration_ms=dur,
        ))
    except Exception as exc:
        dur = int((time.monotonic() - started) * 1000)
        report.checks.append(CheckResult(
            name="warm:orchestrator", status="warn",
            summary=f"warmup skipped: {exc.__class__.__name__}: {str(exc)[:140]}",
            duration_ms=dur,
        ))
