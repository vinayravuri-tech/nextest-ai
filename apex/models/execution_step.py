"""Execution-time step record + the execution log (the full session)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


@dataclass
class ExecutionStep:
    """The result of executing a single step against the live product."""

    step_number: int
    action: str
    description: str
    passed: bool
    actual_result: str = ""
    expected_result: str = ""
    timestamp: str = ""
    url: str = ""
    duration_ms: int = 0
    frustration_score: float = 0.0
    anomalies: List[str] = field(default_factory=list)
    # We store the screenshot path on disk; base64 is loaded on demand for
    # vision calls. Storing both inflates memory needlessly across long runs.
    screenshot_path: str = ""
    screenshot_post_path: str = ""
    selector_used: str = ""
    selector_healed: bool = False
    recovered_after_heal: bool = False
    # Stored separately so the healer can re-execute a failed ``type`` step
    # against a healed selector — without this the original keystrokes
    # would be lost when the selector breaks and we'd only be able to
    # recover ``click`` actions.
    intended_value: str = ""
    error: str = ""
    # Optional DB result attached when action="db_query". Storing the
    # serialised DBQueryResult here keeps the analyser/code-gen path
    # uniform — they only have to look at ExecutionStep, not a separate
    # parallel structure. Empty dict means no DB query ran for this step.
    db_result: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat()

    def to_dict(self) -> Dict[str, object]:
        return {
            "step_number": self.step_number,
            "action": self.action,
            "description": self.description,
            "passed": self.passed,
            "actual_result": self.actual_result,
            "expected_result": self.expected_result,
            "timestamp": self.timestamp,
            "url": self.url,
            "duration_ms": self.duration_ms,
            "frustration_score": self.frustration_score,
            "anomalies": list(self.anomalies),
            "screenshot_path": self.screenshot_path,
            "screenshot_post_path": self.screenshot_post_path,
            "selector_used": self.selector_used,
            "selector_healed": self.selector_healed,
            "recovered_after_heal": self.recovered_after_heal,
            "intended_value": self.intended_value,
            "error": self.error,
            "db_result": dict(self.db_result),
        }


@dataclass
class ExecutionLog:
    """The complete record of a single APEX execution session."""

    session_id: str
    test_case_id: str
    started_at: str = ""
    finished_at: str = ""
    steps: List[ExecutionStep] = field(default_factory=list)
    # Steps from a real exploratory execution phase (Phase 3+).
    exploratory_steps: List[ExecutionStep] = field(default_factory=list)
    # Raw planner suggestions: scenarios worth running but NOT actually
    # executed by Phase 1+2. Kept as plain strings so the analyser doesn't
    # mistake them for failed assertions.
    exploratory_ideas: List[str] = field(default_factory=list)
    video_path: str = ""
    final_url: str = ""
    console_errors: List[str] = field(default_factory=list)
    network_errors: List[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.started_at:
            self.started_at = datetime.now(timezone.utc).isoformat()

    @property
    def all_steps(self) -> List[ExecutionStep]:
        return [*self.steps, *self.exploratory_steps]

    @property
    def passed_count(self) -> int:
        return sum(1 for s in self.all_steps if s.passed)

    @property
    def failed_count(self) -> int:
        return sum(1 for s in self.all_steps if not s.passed)

    def to_dict(self) -> Dict[str, object]:
        return {
            "session_id": self.session_id,
            "test_case_id": self.test_case_id,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "steps": [s.to_dict() for s in self.steps],
            "exploratory_steps": [s.to_dict() for s in self.exploratory_steps],
            "exploratory_ideas": list(self.exploratory_ideas),
            "video_path": self.video_path,
            "final_url": self.final_url,
            "console_errors": list(self.console_errors),
            "network_errors": list(self.network_errors),
        }
