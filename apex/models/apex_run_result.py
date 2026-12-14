"""Top-level run result + the prediction sub-model."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional

from apex.models.bug_finding import BugFinding, SecurityFinding, VideoFinding
from apex.models.execution_step import ExecutionLog
from apex.models.generated_script import GeneratedScript
from apex.models.test_case import TestCase


@dataclass
class PredictionResult:
    """Output of the PredictorAgent."""

    failure_probability: float = 0.0  # 0.0 - 1.0
    risk_band: str = "UNKNOWN"  # LOW | MEDIUM | HIGH | UNKNOWN
    top_risk_factors: List[str] = field(default_factory=list)
    explanation: str = ""

    def to_dict(self) -> Dict[str, object]:
        return {
            "failure_probability": self.failure_probability,
            "risk_band": self.risk_band,
            "top_risk_factors": list(self.top_risk_factors),
            "explanation": self.explanation,
        }


@dataclass
class ApexRunResult:
    """The complete output of a single APEX run."""

    session_id: str
    test_case: TestCase
    execution_log: ExecutionLog
    bugs_found: List[BugFinding] = field(default_factory=list)
    security_findings: List[SecurityFinding] = field(default_factory=list)
    video_findings: List[VideoFinding] = field(default_factory=list)
    prediction_result: Optional[PredictionResult] = None
    generated_script: Optional[GeneratedScript] = None

    pr_url: str = ""
    bug_ticket_urls: List[str] = field(default_factory=list)
    tfs_updated: bool = False
    goal_achieved: bool = False
    # Code-delivery outcome (serialised DeliveryResult). Empty dict if
    # auto-delivery was disabled or the deliverer was unavailable.
    delivery: Dict[str, object] = field(default_factory=dict)
    # Senior-crew analysis attached pre- and post-execution.
    briefing: Dict[str, object] = field(default_factory=dict)
    retrospective: Dict[str, object] = field(default_factory=dict)
    # Panel review outcome (replaces the legacy single review_comments path).
    review_panel: Dict[str, object] = field(default_factory=dict)
    # The scenario this TC proves + whether the run actually achieved it.
    # This is the HONEST verdict — independent of "N/N steps passed".
    scenario_intent: Dict[str, object] = field(default_factory=dict)
    functional_outcome: Dict[str, object] = field(default_factory=dict)

    duration_seconds: int = 0
    report_html_path: str = ""
    report_json_path: str = ""
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    # ── Convenience accessors ───────────────────────────────────────────
    @property
    def total_steps(self) -> int:
        return len(self.execution_log.all_steps)

    @property
    def passed_steps(self) -> int:
        return self.execution_log.passed_count

    @property
    def failed_steps(self) -> int:
        return self.execution_log.failed_count

    @property
    def critical_bugs(self) -> List[BugFinding]:
        return [b for b in self.bugs_found if b.severity == "CRITICAL"]

    def to_dict(self) -> Dict[str, object]:
        return {
            "session_id": self.session_id,
            "test_case": self.test_case.to_dict(),
            "execution_log": self.execution_log.to_dict(),
            "bugs_found": [b.to_dict() for b in self.bugs_found],
            "security_findings": [s.to_dict() for s in self.security_findings],
            "video_findings": [v.to_dict() for v in self.video_findings],
            "prediction_result": self.prediction_result.to_dict() if self.prediction_result else None,
            "generated_script": self.generated_script.to_dict() if self.generated_script else None,
            "pr_url": self.pr_url,
            "bug_ticket_urls": list(self.bug_ticket_urls),
            "tfs_updated": self.tfs_updated,
            "goal_achieved": self.goal_achieved,
            "delivery": dict(self.delivery),
            "briefing": dict(self.briefing),
            "retrospective": dict(self.retrospective),
            "review_panel": dict(self.review_panel),
            "scenario_intent": dict(self.scenario_intent),
            "functional_outcome": dict(self.functional_outcome),
            "duration_seconds": self.duration_seconds,
            "report_html_path": self.report_html_path,
            "report_json_path": self.report_json_path,
            "timestamp": self.timestamp,
            "totals": {
                "total_steps": self.total_steps,
                "passed_steps": self.passed_steps,
                "failed_steps": self.failed_steps,
                "bugs": len(self.bugs_found),
                "critical_bugs": len(self.critical_bugs),
                "security_findings": len(self.security_findings),
            },
        }
