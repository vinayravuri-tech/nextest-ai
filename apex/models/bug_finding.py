"""Bug, security, and video-finding models."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional

SEVERITY_LEVELS = ("CRITICAL", "HIGH", "MEDIUM", "LOW")


@dataclass
class BugFinding:
    """A bug discovered during execution or analysis."""

    title: str
    description: str
    severity: str = "MEDIUM"
    category: str = "UI"  # UI / Logic / Security / Performance / UX
    steps_to_reproduce: List[str] = field(default_factory=list)
    expected: str = ""
    actual: str = ""
    screenshot_path: str = ""
    affected_module: str = ""
    root_cause_hypothesis: str = ""
    confidence: int = 50  # 0-100
    business_impact: str = ""
    affected_user_pct: int = 0
    azure_ticket_url: str = ""
    discovered_at_step: Optional[int] = None
    id: str = field(default_factory=lambda: f"BUG-{uuid.uuid4().hex[:8].upper()}")
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def __post_init__(self) -> None:
        sev = (self.severity or "MEDIUM").upper()
        if sev not in SEVERITY_LEVELS:
            sev = "MEDIUM"
        self.severity = sev
        self.confidence = max(0, min(100, int(self.confidence)))
        self.affected_user_pct = max(0, min(100, int(self.affected_user_pct)))

    def to_dict(self) -> Dict[str, object]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "severity": self.severity,
            "category": self.category,
            "steps_to_reproduce": list(self.steps_to_reproduce),
            "expected": self.expected,
            "actual": self.actual,
            "screenshot_path": self.screenshot_path,
            "affected_module": self.affected_module,
            "root_cause_hypothesis": self.root_cause_hypothesis,
            "confidence": self.confidence,
            "business_impact": self.business_impact,
            "affected_user_pct": self.affected_user_pct,
            "azure_ticket_url": self.azure_ticket_url,
            "discovered_at_step": self.discovered_at_step,
            "timestamp": self.timestamp,
        }


@dataclass
class SecurityFinding:
    """A vulnerability or risky behaviour discovered by the AdversaryAgent."""

    title: str
    attack_type: str  # SQLi / XSS / Boundary / Race / Session / URL
    severity: str = "HIGH"
    payload: str = ""
    response_summary: str = ""
    verdict: str = "safe"  # safe | vulnerable | inconclusive
    description: str = ""
    screenshot_path: str = ""
    id: str = field(default_factory=lambda: f"SEC-{uuid.uuid4().hex[:8].upper()}")
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> Dict[str, object]:
        return {
            "id": self.id,
            "title": self.title,
            "attack_type": self.attack_type,
            "severity": self.severity,
            "payload": self.payload,
            "response_summary": self.response_summary,
            "verdict": self.verdict,
            "description": self.description,
            "screenshot_path": self.screenshot_path,
            "timestamp": self.timestamp,
        }


@dataclass
class VideoFinding:
    """A finding from full-session video analysis (Gemini, Phase 5)."""

    timestamp_seconds: float
    description: str
    severity: str = "LOW"
    category: str = "Visual"
    impact: str = ""

    def to_dict(self) -> Dict[str, object]:
        return {
            "timestamp_seconds": self.timestamp_seconds,
            "description": self.description,
            "severity": self.severity,
            "category": self.category,
            "impact": self.impact,
        }
