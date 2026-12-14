"""Models for generated Java code + AI code review comments."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class ReviewComment:
    """A single AI-authored review comment on a generated script."""

    line_reference: str  # e.g. "method:loginAndNavigate" or "L42-L48"
    severity: str = "info"  # blocker / major / minor / info
    comment: str = ""
    suggestion: str = ""

    def to_dict(self) -> Dict[str, object]:
        return {
            "line_reference": self.line_reference,
            "severity": self.severity,
            "comment": self.comment,
            "suggestion": self.suggestion,
        }


@dataclass
class GeneratedScript:
    """The output of the CoderAgent."""

    class_name: str
    package_name: str = "com.example.automation.tests.apex"
    file_name: str = ""
    java_source: str = ""
    conventions_used: str = ""
    review_comments: List[ReviewComment] = field(default_factory=list)
    confidence: int = 0  # 0-100

    def __post_init__(self) -> None:
        if not self.file_name and self.class_name:
            self.file_name = f"{self.class_name}.java"
        self.confidence = max(0, min(100, int(self.confidence)))

    def to_dict(self) -> Dict[str, object]:
        return {
            "class_name": self.class_name,
            "package_name": self.package_name,
            "file_name": self.file_name,
            "java_source": self.java_source,
            "conventions_used": self.conventions_used,
            "review_comments": [c.to_dict() for c in self.review_comments],
            "confidence": self.confidence,
        }
