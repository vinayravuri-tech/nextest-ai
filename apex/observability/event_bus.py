"""In-process event bus for APEX agent decisions.

What flows through it
---------------------
Each ``AgentDecision`` is a deliberate moment of *reasoning*: not a
debug log line, but a captured "I chose X because Y" record. Example
publishers:

  * NavigatorAgent emits {action: 'click', target: '#login', because:
    'Haiku confidence 95%; matched data-testid'}
  * Verdict aggregator emits {verdict: 'PASS', because: 'url changed +
    DOM text match; vision dissent ignored'}
  * HealerAgent emits {recovered: True, because: 'selector cached from
    prior heal; same URL pattern; ratio 0.91'}
  * CoderAgent emits {chose: 'POMatch', because: 'ModuleDashboardPropertyTest
    nearest neighbour 0.83'}
  * VoiceShell emits {intent: 'run_tc', because: 'rule path tc_id=1003'}

Why a separate bus from logging
-------------------------------
We want:
  - structured, queryable history (the dashboard renders by agent/severity)
  - bounded retention (a deque, 500 events) without flooding the log file
  - cheap subscriber fan-out for SSE / dashboard pollers
  - capability_manifest() — a one-shot describe-yourself for the boot
    beacon (so the dashboard / voice can greet the user with what
    APEX has loaded)

Thread-safety
-------------
Single ``threading.RLock`` around the deque and the subscriber list.
``publish`` is fast (~µs). Subscriber callbacks run inline on the
publishing thread; keep them quick.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Deque, Dict, List, Optional

from apex.utils.logger import get_logger


HISTORY_LIMIT = 500


@dataclass
class AgentDecision:
    """One captured moment of agent reasoning."""

    agent: str                                          # e.g. "navigator", "verdict", "healer"
    action: str                                         # short label of what we did/decided
    why: str                                            # one sentence; the WHY
    confidence: int = 0                                 # 0-100, optional
    severity: str = "info"                              # info | success | warn | failure
    evidence: Dict[str, Any] = field(default_factory=dict)
    session_id: str = ""
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class _EventBus:
    """Process-level singleton. Don't construct directly — use ``get_bus()``."""

    def __init__(self) -> None:
        self.log = get_logger("OBS-BUS")
        self._lock = threading.RLock()
        self._history: Deque[AgentDecision] = deque(maxlen=HISTORY_LIMIT)
        self._subscribers: List[Callable[[AgentDecision], None]] = []

    def publish(self, event: AgentDecision) -> None:
        with self._lock:
            self._history.append(event)
            subs = list(self._subscribers)
        # Fan-out outside the lock so a slow subscriber doesn't block
        # other publishers.
        for cb in subs:
            try:
                cb(event)
            except Exception as exc:
                self.log.debug("Subscriber raised (ignored): %s", exc)

    def recent(self, n: int = 50, *, agent: Optional[str] = None,
               session_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._history)
        if agent:
            items = [e for e in items if e.agent == agent]
        if session_id:
            items = [e for e in items if e.session_id == session_id]
        return [e.to_dict() for e in items[-n:]]

    def subscribe(self, callback: Callable[[AgentDecision], None]) -> None:
        with self._lock:
            self._subscribers.append(callback)

    def unsubscribe(self, callback: Callable[[AgentDecision], None]) -> None:
        with self._lock:
            try:
                self._subscribers.remove(callback)
            except ValueError:
                pass


_INSTANCE: Optional[_EventBus] = None
_INSTANCE_LOCK = threading.Lock()


def get_bus() -> _EventBus:
    global _INSTANCE
    if _INSTANCE is not None:
        return _INSTANCE
    with _INSTANCE_LOCK:
        if _INSTANCE is None:
            _INSTANCE = _EventBus()
    return _INSTANCE


# ────────────────────────────────────────────────────────────────────────
# Convenience functions — keep call-sites short on the publisher side.
# ────────────────────────────────────────────────────────────────────────
def publish(
    *,
    agent: str,
    action: str,
    why: str,
    confidence: int = 0,
    severity: str = "info",
    evidence: Optional[Dict[str, Any]] = None,
    session_id: str = "",
) -> None:
    """Convenience: build + publish a decision in one call."""
    get_bus().publish(AgentDecision(
        agent=agent, action=action, why=why,
        confidence=confidence, severity=severity,
        evidence=dict(evidence or {}),
        session_id=session_id,
    ))


def recent(n: int = 50, *, agent: Optional[str] = None,
           session_id: Optional[str] = None) -> List[Dict[str, Any]]:
    return get_bus().recent(n, agent=agent, session_id=session_id)


def subscribe(callback: Callable[[AgentDecision], None]) -> None:
    get_bus().subscribe(callback)


# ────────────────────────────────────────────────────────────────────────
# Capability manifest — used by the dashboard's boot beacon
# ────────────────────────────────────────────────────────────────────────
def capability_manifest() -> Dict[str, Any]:
    """Describe-yourself for the boot beacon.

    Cheap probes only — this is called on dashboard load and should
    return in <500ms. Anything slow (live API ping, embedder load) is
    answered with ``"unknown"`` and a hint to run ``apex doctor``.
    """
    log = get_logger("OBS-BUS")
    manifest: Dict[str, Any] = {
        "name": "APEX",
        "tagline": "Autonomous Product Experience agent",
        "version": _version(),
        "agents": _agents_summary(),
        "gates": _quality_gates(),
        "voice": _voice_summary(),
        "ide": _ide_summary(),
        "db": _db_summary(),
        "rag": _rag_summary(),
        "embedder": _embedder_summary(),
        "product": _product_summary(),
        "budget": _budget_summary(),
        "last_run": _last_run_summary(),
    }
    try:
        log.debug("Capability manifest produced: %d top-level keys", len(manifest))
    except Exception:
        pass
    return manifest


# Each helper below is best-effort — never raises into the caller.
def _version() -> str:
    return "1.0"


def _agents_summary() -> Dict[str, Any]:
    # Hard-coded roster — these are the components we actually have
    # implementations for. Keep in sync with apex.agents.* and apex.quality.*.
    roster = [
        ("Navigator",  "Drives Selenium via Haiku-decided actions"),
        ("Analyser",   "Deep-thinks bugs from execution evidence"),
        ("Healer",     "Recovers from broken selectors (cache + vision + ReAct)"),
        ("Coder",      "Generates the Java TestNG test class"),
        ("DB Agent",   "Executes read-only SQL across team JdbcTemplates"),
        ("Adversary",  "Bounded red-team probing of forms"),
        ("Integrator", "Files bugs, raises PRs, updates TFS"),
        ("Reporter",   "Renders run reports (HTML + JSON)"),
        ("Memory",     "Vector recall of past runs + heals + bugs"),
        ("Predictor",  "XGBoost failure-probability scoring"),
        ("PO Repair",  "Self-evolves Page Objects from successful heals"),
        ("Code Panel", "3-reviewer parallel critique (Scripter / Coder / QA)"),
        ("Briefing",   "Pre-flight risk brief"),
        ("Retrospective", "Post-run learning + follow-ups"),
        ("Voice Shell", "Hey APEX dispatch + multi-turn conversation"),
    ]
    return {"count": len(roster), "roster": [{"name": n, "role": r} for n, r in roster]}


def _quality_gates() -> List[Dict[str, str]]:
    return [
        {"name": "Multi-evidence verdict", "purpose": "deterministic signals trump vision"},
        {"name": "Selector verifier",      "purpose": "pre-click verify + disambiguate"},
        {"name": "Compile gate (javac)",   "purpose": "refuse uncompilable Java"},
        {"name": "Cost tracker",           "purpose": "USD budget ceiling"},
    ]


def _voice_summary() -> Dict[str, Any]:
    out = {"available": False, "wake_active": False, "browser_path": True}
    try:
        from apex.voice.voice_input import VoiceInput
        out["available"] = bool(VoiceInput().available)
    except Exception:
        pass
    try:
        from apex.voice.voice_shell import get_voice_shell
        out["wake_active"] = bool(get_voice_shell().wake_loop_active)
    except Exception:
        pass
    return out


def _ide_summary() -> Dict[str, Any]:
    try:
        from apex.integration.intellij_launcher import find_intellij
        exe = find_intellij()
        return {"found": bool(exe), "path": str(exe) if exe else ""}
    except Exception:
        return {"found": False, "path": ""}


def _db_summary() -> Dict[str, Any]:
    try:
        from apex.codegen.db_config import DBConfig
        cfg = DBConfig.discover()
        engines: Dict[str, int] = {}
        for c in cfg.connections.values():
            engines[c.engine] = engines.get(c.engine, 0) + 1
        return {
            "templates": len(cfg.connections),
            "queries": len(cfg.queries),
            "modules": len(cfg.queries_by_module),
            "by_engine": engines,
        }
    except Exception:
        return {"templates": 0, "queries": 0, "modules": 0, "by_engine": {}}


def _rag_summary() -> Dict[str, Any]:
    from pathlib import Path
    from apex.config import get_config
    cfg = get_config()
    if not cfg.has_local_repo:
        return {"available": False}
    java_root = Path(cfg.local_repo_path) / "src/test/java"
    page_root = Path(cfg.local_repo_path) / "src/test/java/com/example/app/pages"
    try:
        java_files = sum(1 for _ in java_root.rglob("*.java")) if java_root.exists() else 0
    except Exception:
        java_files = 0
    try:
        page_files = sum(1 for _ in page_root.rglob("*Page.java")) if page_root.exists() else 0
    except Exception:
        page_files = 0
    return {"available": True, "java_files": java_files, "page_objects": page_files}


def _product_summary() -> Dict[str, Any]:
    """Product URL + creds-readiness so the boot beacon can flag missing creds."""
    from apex.config import get_config
    cfg = get_config()
    return {
        "url": cfg.product_url or "",
        "has_username": bool(cfg.product_username),
        "has_password": bool(cfg.product_password),
        "ready": bool(cfg.product_url and cfg.product_username and cfg.product_password),
    }


def _embedder_summary() -> Dict[str, Any]:
    try:
        from apex.memory.embedding_client import EmbeddingClient
        return EmbeddingClient().describe()
    except Exception:
        return {"provider": "unknown"}


def _budget_summary() -> Dict[str, Any]:
    try:
        from apex.quality.cost_tracker import get_tracker
        snap = get_tracker().snapshot()
        return {
            "budget_usd": snap.budget_usd,
            "spent_usd": round(snap.total_usd, 4),
            "calls": snap.total_calls,
            "over_budget": snap.over_budget,
        }
    except Exception:
        return {"budget_usd": 0.0, "spent_usd": 0.0, "calls": 0, "over_budget": False}


def _last_run_summary() -> Dict[str, Any]:
    from pathlib import Path
    import json as _json
    from apex.config import get_config
    cfg = get_config()
    reports_dir = Path(cfg.reports_dir)
    if not reports_dir.exists():
        return {}
    candidates = sorted(reports_dir.glob("*.json"),
                        key=lambda p: p.stat().st_mtime, reverse=True)
    if not candidates:
        return {}
    try:
        data = _json.loads(candidates[0].read_text(encoding="utf-8"))
    except Exception:
        return {}
    totals = data.get("totals") or {}
    return {
        "session_id": data.get("session_id", ""),
        "test_case": (data.get("test_case") or {}).get("id", ""),
        "title":     (data.get("test_case") or {}).get("title", ""),
        "passed_steps": totals.get("passed_steps", 0),
        "total_steps":  totals.get("total_steps", 0),
        "bugs":         totals.get("bugs", 0),
        "ts":           candidates[0].stat().st_mtime,
    }
